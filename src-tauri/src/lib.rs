//! FocusAI for Windows: a private record of where your time goes.

mod agent;
mod browser;
mod classify;
mod coach;
mod commands;
mod conversation;
mod db;
mod engine;
mod history;
mod phone;
mod sensor;
mod speech;
mod startup;
mod time;

use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use base64::Engine as _;
use tauri::menu::{Menu, MenuItem};
use tauri::path::BaseDirectory;
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, WindowEvent};
use tauri_plugin_notification::NotificationExt;

use crate::db::{Db, SessionKind};
use crate::engine::{Engine, Notice};
use crate::phone::PhoneSync;
use crate::speech::{Models, Speech};

const SPEECH_MODEL: &str = "ggml-base.en-q5_1.bin";
const CONVERSATION_MODEL: &str = "conversation";

/// A random 256-bit value, safe to use in a URL.
fn secret() -> String {
    let mut bytes = [0; 32];
    getrandom::fill(&mut bytes).expect("Windows provides random numbers");
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes)
}

/// Tell the page whether it can be seen, so it stops drawing in the tray.
fn set_page_visible(app: &AppHandle, visible: bool) {
    if let Some(window) = app.get_webview_window("main") {
        let page: &tauri::Webview = window.as_ref();
        let _ = if visible { page.show() } else { page.hide() };
    }
}

fn show(app: &AppHandle) {
    set_page_visible(app, true);
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn notify(app: &AppHandle, notice: &Notice) {
    let listening;
    let (title, body) = match notice {
        Notice::ListeningFor(phone) => {
            listening = format!("{phone} started a voice session. It listens until the session ends.");
            ("The microphone is on", listening.as_str())
        }
        Notice::Suggestion(message) => ("FocusAI", message.as_str()),
        Notice::SessionDone(SessionKind::Focus) => {
            ("Focus session complete", "Nice work. Time to look up for a minute.")
        }
        Notice::SessionDone(SessionKind::Break) => ("Break over", "Ready when you are."),
    };
    if let Err(cause) = app.notification().builder().title(title).body(body).show() {
        tracing::warn!("A notification could not be shown: {cause}");
    }
}

/// Sample once a second and tell the window when something changed.
fn watch(app: AppHandle, engine: Arc<Engine>, closing: Arc<AtomicBool>) {
    let mut last = None;
    while !closing.load(Ordering::Relaxed) {
        let (window, idle) =
            if engine.monitoring() { (sensor::foreground(), sensor::idle_seconds()) } else { (None, 0) };
        match engine.tick(time::now(), window, idle) {
            Ok(notices) => notices.iter().for_each(|notice| notify(&app, notice)),
            Err(cause) => tracing::error!("Activity could not be recorded: {cause}"),
        }
        app.state::<Arc<Speech>>().follow(engine.listens());
        let live = engine.live();
        if last.as_ref() != Some(&live) {
            let _ = app.emit("live", &live);
            last = Some(live);
        }
        std::thread::sleep(Duration::from_secs(1));
    }
}

fn tray(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open FocusAI", true, None::<&str>)?;
    let toggle = MenuItem::with_id(app, "toggle", "Pause or resume monitoring", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &toggle, &quit])?;
    let mut tray = TrayIconBuilder::new()
        .tooltip("FocusAI")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => show(app),
            "toggle" => {
                let engine = app.state::<Arc<Engine>>();
                let changed = engine.preferences().and_then(|mut values| {
                    values.monitoring = !values.monitoring;
                    engine.save_preferences(values, time::now())
                });
                match changed {
                    Ok(values) => drop(app.emit("preferences", values)),
                    Err(cause) => tracing::error!("Monitoring could not be changed: {cause}"),
                }
            }
            "quit" => app.exit(0),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                show(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)?;
    Ok(())
}

fn models(app: &AppHandle) -> Option<Models> {
    let find = |variable: &str, name: &str| -> Option<PathBuf> {
        let chosen = std::env::var_os(variable).map(PathBuf::from);
        let bundled = app.path().resolve(format!("models/{name}"), BaseDirectory::Resource).ok();
        chosen.into_iter().chain(bundled).find(|path| path.exists())
    };
    Some(Models {
        speech: find("FOCUSAI_SPEECH_MODEL", SPEECH_MODEL)?,
        conversation: find("FOCUSAI_CONVERSATION_MODEL", CONVERSATION_MODEL)?,
    })
}

fn start_logging(directory: &std::path::Path) {
    let folder = directory.join("logs");
    if std::fs::create_dir_all(&folder).is_err() {
        return;
    }
    let file = tracing_appender::rolling::Builder::new()
        .rotation(tracing_appender::rolling::Rotation::DAILY)
        .filename_prefix("focusai")
        .filename_suffix("log")
        .max_log_files(5)
        .build(folder);
    if let Ok(file) = file {
        let _ = tracing_subscriber::fmt()
            .with_ansi(false)
            .with_max_level(tracing::Level::INFO)
            .with_writer(std::sync::Mutex::new(file))
            .try_init();
    }
}

fn set_up(app: &AppHandle, closing: Arc<AtomicBool>) -> Result<(), Box<dyn std::error::Error>> {
    let directory = db::data_directory();
    let engine = Arc::new(Engine::new(Db::open(&directory.join("focusai.db"))?)?);
    let speech = Arc::new(Speech::new(models(app), engine.clone()));
    let sync = Arc::new(PhoneSync::new(engine.clone(), speech.clone()));
    app.manage(engine.clone());
    app.manage(sync.clone());
    app.manage(speech);

    tauri::async_runtime::spawn(browser::serve(engine.clone()));
    if engine.db.setting("phone_sync")?.as_deref() == Some("on") {
        // Phone sync is optional, so the app opens even if it can't start.
        if let Err(cause) = tauri::async_runtime::block_on(async { sync.start(&directory, commands::phone_address()) })
        {
            tracing::warn!("Phone sync could not start: {cause}");
        }
    }
    if std::env::var_os("FOCUSAI_DATA").is_none() {
        startup::refresh();
    }
    tray(app)?;
    let handle = app.clone();
    std::thread::spawn(move || watch(handle, engine, closing));
    if std::env::args().any(|argument| argument == startup::HIDDEN) {
        set_page_visible(app, false);
    } else {
        show(app);
    }
    Ok(())
}

pub fn run() {
    start_logging(&db::data_directory());
    let closing = Arc::new(AtomicBool::new(false));
    let stop = closing.clone();
    let mut builder = tauri::Builder::default();
    // A separate data folder means a separate, independent copy, for testing.
    if std::env::var_os("FOCUSAI_DATA").is_none() {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _, _| show(app)));
    }
    let app = builder
        .plugin(tauri_plugin_notification::init())
        .invoke_handler(tauri::generate_handler![
            commands::live,
            commands::day,
            commands::report,
            commands::insights,
            commands::recent,
            commands::sessions,
            commands::start_session,
            commands::end_session,
            commands::clear_finished,
            commands::answer_suggestion,
            commands::preferences,
            commands::save_preferences,
            commands::rules,
            commands::save_rule,
            commands::startup,
            commands::set_startup,
            commands::export,
            commands::delete_activity,
            commands::phone,
            commands::set_phone_sync,
            commands::pair_phone,
            commands::remove_phone,
            commands::voice_available,
            commands::voice_level,
        ])
        .setup(move |app| set_up(app.handle(), closing))
        // Closing the window keeps FocusAI running in the tray.
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
                set_page_visible(window.app_handle(), false);
            }
        })
        .build(tauri::generate_context!());
    match app {
        Ok(app) => app.run(move |app, event| {
            if let tauri::RunEvent::Exit = event {
                stop.store(true, Ordering::Relaxed);
                app.state::<Arc<PhoneSync>>().stop();
                app.state::<Arc<Engine>>().close();
            }
        }),
        Err(cause) => {
            tracing::error!("FocusAI could not start: {cause}");
            startup::show_error("FocusAI could not start. Details are in the FocusAI log file.");
        }
    }
}
