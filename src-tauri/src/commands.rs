//! Everything the window can ask for. The window has no other access.

use std::net::{Ipv4Addr, SocketAddr};
use std::sync::Arc;

use serde::Serialize;
use tauri::{AppHandle, Manager, State};
use ts_rs::TS;

use crate::agent::{Period, Report};
use crate::classify::{self, RuleKind};
use crate::db::{self, Mode, Preferences, Rule, Session, SessionKind, SessionTotals};
use crate::engine::{Day, Engine, Error, Insights, Live, Recent, Result};
use crate::phone::{self, Pairing, PhoneStatus, PhoneSync};
use crate::speech::{Listening, Speech};
use crate::{startup, time};

type App<'a> = State<'a, Arc<Engine>>;
type Sync<'a> = State<'a, Arc<PhoneSync>>;

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct SessionLog {
    pub totals: SessionTotals,
    pub recent: Vec<Session>,
}

pub fn phone_address() -> SocketAddr {
    let port = std::env::var("FOCUSAI_PHONE_PORT").ok().and_then(|port| port.parse().ok()).unwrap_or(phone::PORT);
    SocketAddr::from((Ipv4Addr::UNSPECIFIED, port))
}

#[tauri::command(async)]
pub fn live(engine: App) -> Live {
    engine.live()
}

#[tauri::command(async)]
pub fn day(engine: App) -> Result<Day> {
    engine.day(time::now())
}

#[tauri::command(async)]
pub fn report(engine: App, period: Period) -> Result<Report> {
    engine.report(period, time::now())
}

#[tauri::command(async)]
pub fn insights(engine: App) -> Result<Insights> {
    engine.insights(time::now())
}

#[tauri::command(async)]
pub fn recent(engine: App) -> Result<Vec<Recent>> {
    engine.recent(time::now())
}

#[tauri::command(async)]
pub fn sessions(engine: App) -> Result<SessionLog> {
    Ok(SessionLog { totals: engine.db.session_totals()?, recent: engine.db.recent_sessions()? })
}

#[tauri::command(async)]
pub fn start_session(engine: App, speech: State<Speech>, focus: bool, mode: Mode, minutes: i64) -> Result<Live> {
    let kind = if focus { SessionKind::Focus } else { SessionKind::Break };
    let allowed = if focus { db::FOCUS_MINUTES.contains(&minutes) } else { minutes == 5 };
    if !allowed {
        return Err(Error::text("Choose one of the available durations."));
    }
    let mode = if focus { mode } else { Mode::Apps };
    let session = engine.start(kind, mode, minutes, time::now())?;
    if mode.listens()
        && let Err(cause) = speech.listen(session.id)
    {
        engine.discard(session.id)?;
        return Err(cause);
    }
    Ok(engine.live())
}

#[tauri::command(async)]
pub fn end_session(engine: App, speech: State<Speech>) -> Result<Live> {
    engine.end(time::now())?;
    speech.follow(None);
    Ok(engine.live())
}

#[tauri::command(async)]
pub fn clear_finished(engine: App) -> Live {
    engine.clear_finished();
    engine.live()
}

#[tauri::command(async)]
pub fn answer_suggestion(engine: App, id: u32, accepted: bool) -> Result<Live> {
    engine.answer(id, accepted, time::now())?;
    Ok(engine.live())
}

#[tauri::command(async)]
pub fn preferences(engine: App) -> Result<Preferences> {
    engine.preferences()
}

#[tauri::command(async)]
pub fn save_preferences(engine: App, monitoring: bool, retention_days: i64, focus_minutes: i64) -> Result<Preferences> {
    engine.save_preferences(Preferences { monitoring, retention_days, focus_minutes }, time::now())
}

#[tauri::command(async)]
pub fn rules(engine: App) -> Result<Vec<Rule>> {
    Ok(engine.db.rules()?)
}

#[tauri::command(async)]
pub fn save_rule(engine: App, kind: RuleKind, pattern: String, state: Option<classify::State>) -> Result<Vec<Rule>> {
    engine.save_rule(kind, &pattern, state)?;
    Ok(engine.db.rules()?)
}

#[tauri::command(async)]
pub fn startup() -> bool {
    startup::enabled()
}

#[tauri::command(async)]
pub fn set_startup(enabled: bool) -> Result<bool> {
    startup::set(enabled).map_err(|_| Error::text("Windows did not allow this change."))?;
    Ok(startup::enabled())
}

/// Save everything to the Downloads folder and return the file's name.
#[tauri::command(async)]
pub fn export(app: AppHandle, engine: App) -> Result<String> {
    let failed = |_| Error::text("Your data could not be saved to Downloads. Please try again.");
    let now = time::now();
    let mut data = engine.db.export()?;
    data["exported_at"] = time::text(now).into();
    let name = format!("focusai-data-export-{}.json", now.format("%Y-%m-%d-%H%M%S"));
    let folder = app.path().download_dir().map_err(|_| Error::text("Your Downloads folder could not be found."))?;
    std::fs::write(folder.join(&name), format!("{data:#}")).map_err(failed)?;
    Ok(name)
}

#[tauri::command(async)]
pub fn delete_activity(engine: App) -> Result<usize> {
    engine.delete_activity()
}

#[tauri::command(async)]
pub fn phone(sync: Sync) -> Result<PhoneStatus> {
    sync.status()
}

#[tauri::command]
pub async fn set_phone_sync(engine: App<'_>, sync: Sync<'_>, enabled: bool) -> Result<PhoneStatus> {
    if enabled {
        let started = sync.start(&db::data_directory(), phone_address()).map_err(|cause| {
            tracing::warn!("Phone sync could not start: {cause}");
            Error::text("Phone connection could not start. Another program may be using port 5443.")
        });
        started?;
    } else {
        sync.stop();
    }
    engine.db.save_setting("phone_sync", if enabled { "on" } else { "off" })?;
    sync.status()
}

#[tauri::command(async)]
pub fn pair_phone(sync: Sync) -> Result<Pairing> {
    sync.pairing()
}

#[tauri::command(async)]
pub fn remove_phone(engine: App, sync: Sync, id: String) -> Result<PhoneStatus> {
    engine.db.remove_device(&id)?;
    sync.status()
}

#[tauri::command(async)]
pub fn voice_available(speech: State<Speech>) -> bool {
    speech.available()
}

#[tauri::command(async)]
pub fn voice_level(speech: State<Speech>) -> Listening {
    speech.level()
}
