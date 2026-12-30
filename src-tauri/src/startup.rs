//! Starting with Windows, and the one message shown when starting fails.

use windows::Win32::UI::WindowsAndMessaging::{MB_ICONERROR, MessageBoxW};
use windows::core::{HSTRING, w};
use winreg::RegKey;
use winreg::enums::HKEY_CURRENT_USER;

pub const HIDDEN: &str = "--hidden";
const KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
const NAME: &str = "FocusAI";

fn command() -> std::io::Result<String> {
    Ok(format!("\"{}\" {HIDDEN}", std::env::current_exe()?.display()))
}

fn saved() -> Option<String> {
    RegKey::predef(HKEY_CURRENT_USER).open_subkey(KEY).ok()?.get_value(NAME).ok()
}

pub fn enabled() -> bool {
    command().is_ok_and(|command| saved().as_deref() == Some(command.as_str()))
}

pub fn set(enabled: bool) -> std::io::Result<()> {
    let (key, _) = RegKey::predef(HKEY_CURRENT_USER).create_subkey(KEY)?;
    if enabled {
        key.set_value(NAME, &command()?)
    } else if saved().is_some() {
        key.delete_value(NAME)
    } else {
        Ok(())
    }
}

/// Point an existing entry at this version, for people who had it turned on.
pub fn refresh() {
    if !cfg!(debug_assertions)
        && saved().is_some()
        && !enabled()
        && let Err(cause) = set(true)
    {
        tracing::warn!("The startup entry could not be updated: {cause}");
    }
}

pub fn show_error(message: &str) {
    // SAFETY: both strings are valid and null-terminated for the call.
    unsafe { MessageBoxW(None, &HSTRING::from(message), w!("FocusAI"), MB_ICONERROR) };
}
