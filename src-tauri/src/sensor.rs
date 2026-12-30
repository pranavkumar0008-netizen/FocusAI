//! What Windows can tell us: the window in front and the time since the last
//! input. FocusAI never installs a keyboard or mouse hook.

use windows::Win32::Foundation::{CloseHandle, HWND};
use windows::Win32::System::SystemInformation::GetTickCount;
use windows::Win32::System::Threading::{
    OpenProcess, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION, QueryFullProcessImageNameW,
};
use windows::Win32::UI::Input::KeyboardAndMouse::{GetLastInputInfo, LASTINPUTINFO};
use windows::Win32::UI::WindowsAndMessaging::{
    FindWindowExW, GetForegroundWindow, GetWindowTextW, GetWindowThreadProcessId,
};
use windows::core::{PWSTR, w};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Window {
    pub process: String,
    pub title: String,
}

fn process_name(window: HWND) -> Option<String> {
    let mut id = 0;
    let mut buffer = [0u16; 1024];
    let mut length = buffer.len() as u32;
    // SAFETY: the handle is checked before use and closed once, and the buffer
    // outlives the call that fills it.
    unsafe {
        GetWindowThreadProcessId(window, Some(&mut id));
        let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, id).ok()?;
        let named = QueryFullProcessImageNameW(process, PROCESS_NAME_WIN32, PWSTR(buffer.as_mut_ptr()), &mut length);
        let _ = CloseHandle(process);
        named.ok()?;
    }
    let path = String::from_utf16_lossy(&buffer[..length as usize]);
    path.rsplit('\\').next().filter(|name| !name.is_empty()).map(str::to_string)
}

pub fn foreground() -> Option<Window> {
    let mut buffer = [0u16; 1024];
    // SAFETY: window handles may become stale at any time; these calls then
    // fail or return nothing instead of misbehaving.
    let (window, length) = unsafe {
        let window = GetForegroundWindow();
        if window.is_invalid() {
            return None;
        }
        (window, GetWindowTextW(window, &mut buffer))
    };
    let mut process = process_name(window)?;
    if process.eq_ignore_ascii_case("ApplicationFrameHost.exe") {
        // Store apps are drawn by this host; the app itself is a child window.
        // SAFETY: as above.
        let child = unsafe { FindWindowExW(Some(window), None, w!("Windows.UI.Core.CoreWindow"), None) };
        if let Some(name) = child.ok().and_then(process_name) {
            process = name;
        }
    }
    Some(Window { process, title: String::from_utf16_lossy(&buffer[..length.max(0) as usize]) })
}

/// Seconds since the keyboard or mouse was last used.
pub fn idle_seconds() -> i64 {
    let mut info = LASTINPUTINFO { cbSize: size_of::<LASTINPUTINFO>() as u32, dwTime: 0 };
    // SAFETY: `info` is a valid structure of the size it declares. The tick
    // counter wraps every 49 days, which wrapping subtraction handles.
    unsafe {
        if GetLastInputInfo(&mut info).as_bool() {
            i64::from(GetTickCount().wrapping_sub(info.dwTime) / 1000)
        } else {
            0
        }
    }
}
