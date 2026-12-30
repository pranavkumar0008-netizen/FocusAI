//! Encrypted sync with paired phones on the local network.
//!
//! Phones can only reach the few routes below. Every route except pairing
//! needs that phone's token, and the QR code carries this PC's certificate
//! fingerprint so the phone can tell it is talking to the right computer.

use std::net::{IpAddr, Ipv4Addr, SocketAddr, UdpSocket};
use std::path::Path;
use std::sync::{Arc, LazyLock, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use axum::extract::{ConnectInfo, DefaultBodyLimit, Extension, Request, State as Shared};
use axum::http::StatusCode;
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use axum_server::Handle;
use axum_server::tls_rustls::RustlsConfig;
use base64::Engine as _;
use regex::Regex;
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use subtle::ConstantTimeEq;
use ts_rs::TS;

use crate::agent::Period;
use crate::browser::bearer;
use crate::classify::{RuleKind, State};
use crate::db::{Device, FOCUS_MINUTES, Mode, PhoneUse};
use crate::engine::{Engine, Error, Notice, Result};
use crate::speech::Speech;
use crate::{secret, time};

pub const PORT: u16 = 5443;
const CODE_TTL: Duration = Duration::from_secs(5 * 60);
const MAX_ATTEMPTS: u8 = 5;
const MAX_RECORDS: usize = 500;
const MAX_BODY_BYTES: usize = 512 * 1024;
const DAY_SECONDS: i64 = 24 * 60 * 60;

static PACKAGE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$").unwrap());

fn hex(bytes: impl AsRef<[u8]>) -> String {
    bytes.as_ref().iter().map(|byte| format!("{byte:02x}")).collect()
}

/// Tokens are random 256-bit values, so a plain digest is enough.
fn hash(token: &str) -> String {
    hex(Sha256::digest(token.as_bytes()))
}

fn clean(value: &str, limit: usize) -> String {
    let visible: String = value.chars().filter(|c| !c.is_control()).collect();
    visible.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(limit).collect()
}

/// One single-use code at a time, shown as a QR on this PC.
#[derive(Default)]
struct PairingCode(Mutex<Option<(String, Instant, u8)>>);

impl PairingCode {
    fn slot(&self) -> MutexGuard<'_, Option<(String, Instant, u8)>> {
        self.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn create(&self) -> String {
        let code = secret();
        *self.slot() = Some((code.clone(), Instant::now() + CODE_TTL, 0));
        code
    }

    fn redeem(&self, offered: &str) -> bool {
        let mut slot = self.slot();
        let Some((code, expires, attempts)) = slot.as_mut() else { return false };
        let valid = Instant::now() < *expires;
        let matches = valid && bool::from(code.as_bytes().ct_eq(offered.as_bytes()));
        *attempts += 1;
        if matches || !valid || *attempts >= MAX_ATTEMPTS {
            *slot = None;
        }
        matches
    }
}

struct Context {
    engine: Arc<Engine>,
    speech: Arc<Speech>,
    codes: PairingCode,
}

type App = Shared<Arc<Context>>;

struct Reply(StatusCode, String);

impl Reply {
    fn new(status: StatusCode, message: &str) -> Self {
        Reply(status, message.into())
    }
}

impl From<Error> for Reply {
    fn from(error: Error) -> Self {
        if let Error::Data(cause) = &error {
            tracing::error!("Phone sync could not use the database: {cause}");
        }
        Reply(StatusCode::INTERNAL_SERVER_ERROR, error.to_string())
    }
}

impl From<rusqlite::Error> for Reply {
    fn from(cause: rusqlite::Error) -> Self {
        Error::from(cause).into()
    }
}

impl IntoResponse for Reply {
    fn into_response(self) -> Response {
        (self.0, Json(json!({ "error": self.1 }))).into_response()
    }
}

type Answer = std::result::Result<Response, Reply>;

fn on_local_network(address: IpAddr) -> bool {
    match address {
        IpAddr::V4(address) => address.is_private() || address.is_loopback() || address.is_link_local(),
        IpAddr::V6(address) => address.is_loopback(),
    }
}

async fn local_only(ConnectInfo(peer): ConnectInfo<SocketAddr>, request: Request, next: Next) -> Response {
    if !on_local_network(peer.ip()) {
        return Reply::new(StatusCode::FORBIDDEN, "Local network only.").into_response();
    }
    next.run(request).await
}

#[derive(Clone)]
struct DeviceId(String);

async fn paired(Shared(app): App, mut request: Request, next: Next) -> Answer {
    let token = bearer(request.headers());
    let device = if token.is_empty() { None } else { app.engine.db.device_for_token(&hash(token))? };
    let device = device.ok_or_else(|| Reply::new(StatusCode::UNAUTHORIZED, "This phone is not paired."))?;
    request.extensions_mut().insert(DeviceId(device));
    Ok(next.run(request).await)
}

#[derive(Deserialize)]
struct PairRequest {
    #[serde(default)]
    code: String,
    #[serde(default)]
    name: String,
}

async fn pair(Shared(app): App, Json(body): Json<PairRequest>) -> Answer {
    if !app.codes.redeem(&body.code) {
        return Err(Reply::new(StatusCode::FORBIDDEN, "This code has expired. Show a new one on your PC."));
    }
    let name = clean(&body.name, 60);
    let name = if name.is_empty() { "Android phone" } else { &name };
    let (id, token) = (uuid::Uuid::new_v4().to_string(), secret());
    app.engine.db.add_device(&id, name, &hash(&token))?;
    Ok((StatusCode::CREATED, Json(json!({ "device_id": id, "token": token }))).into_response())
}

fn session_json(engine: &Engine) -> Result<Value> {
    let now = time::now();
    Ok(engine.db.active_session(now)?.map_or(Value::Null, |session| {
        json!({
            "id": session.id,
            "type": session.kind,
            "mode": session.mode,
            // Lets the phone count down correctly when the two clocks differ.
            "remaining_ms": (session.ends_at - now).num_milliseconds().max(0),
            "started_at_ms": time::epoch_ms(session.started_at),
            "ends_at_ms": time::epoch_ms(session.ends_at),
        })
    }))
}

async fn state(Shared(app): App) -> Answer {
    let now = time::now();
    let day = app.engine.day(now)?;
    let live = app.engine.live();
    let report = app.engine.report(Period::Today, now)?;
    let categories = app.engine.phone_categories()?;
    let modes: &[Mode] = if app.speech.available() { &[Mode::Apps, Mode::Both, Mode::Voice] } else { &[Mode::Apps] };
    Ok(Json(json!({
        "session": session_json(&app.engine)?,
        "focus_duration_options": FOCUS_MINUTES,
        "modes": modes,
        "categories": categories,
        "session_score": live.score,
        "microphone": live.microphone,
        "coach": { "summary": report.summary, "tips": report.tips },
        "desktop": {
            "score": day.pc.score,
            "focus_seconds": day.pc.totals.focused,
            "distraction_seconds": day.pc.totals.distracted,
        },
        "phone": {
            "total_seconds": day.phone.totals.total(),
            "distracted_seconds": day.phone.totals.distracted,
            "during_focus": {
                "sessions": day.phone.focus_sessions,
                "opens": day.phone.focus_opens,
                "seconds": day.phone.focus_seconds,
            },
        },
    }))
    .into_response())
}

#[derive(Deserialize)]
struct UsageRecord {
    id: String,
    package: String,
    #[serde(default)]
    label: Option<String>,
    started_at_ms: i64,
    duration_seconds: i64,
    #[serde(default)]
    state: Option<State>,
}

#[derive(Deserialize)]
struct Upload {
    records: Vec<UsageRecord>,
    /// Whether Android lets the app see usage at all.
    #[serde(default)]
    allowed: Option<bool>,
}

fn accept(record: UsageRecord, now_ms: i64) -> Option<(String, PhoneUse)> {
    // Allow for small differences between the two clocks.
    let latest = now_ms + 10 * 60 * 1000;
    let valid = (1..=100).contains(&record.id.chars().count())
        && record.package.len() <= 200
        && PACKAGE.is_match(&record.package)
        && (1..=DAY_SECONDS).contains(&record.duration_seconds)
        && record.started_at_ms > 0
        && record.started_at_ms.checked_add(record.duration_seconds * 1000)? <= latest;
    let label = clean(record.label.as_deref().unwrap_or(""), 80);
    valid.then(|| {
        let label = if label.is_empty() { record.package.clone() } else { label };
        (
            record.id,
            PhoneUse {
                package: record.package,
                label,
                started_ms: record.started_at_ms,
                seconds: record.duration_seconds,
                state: record.state,
            },
        )
    })
}

async fn usage(Shared(app): App, Extension(device): Extension<DeviceId>, Json(body): Json<Upload>) -> Answer {
    let invalid = |message: &str| Reply::new(StatusCode::BAD_REQUEST, message);
    if body.records.len() > MAX_RECORDS {
        return Err(invalid("Send at most 500 usage records at a time."));
    }
    if let Some(allowed) = body.allowed {
        app.engine.db.set_usage_allowed(&device.0, allowed)?;
    }
    let now = time::epoch_ms(time::now());
    let records: Option<Vec<_>> = body.records.into_iter().map(|record| accept(record, now)).collect();
    let records = records.ok_or_else(|| invalid("A usage record is not valid."))?;
    app.engine.db.save_phone_use(&device.0, &records)?;
    let from = records.iter().map(|(_, item)| item.started_ms).min().and_then(time::from_epoch_ms);
    let to = records.iter().map(|(_, item)| item.started_ms + item.seconds * 1000).max().and_then(time::from_epoch_ms);
    if let (Some(from), Some(to)) = (from, to) {
        app.engine.phone_synced(from, to, time::now())?;
    }
    Ok(Json(json!({ "stored": records.len() })).into_response())
}

#[derive(Deserialize)]
struct Category {
    package: String,
    state: State,
}

#[derive(Deserialize)]
struct Categories {
    categories: Vec<Category>,
}

/// Keep the categories chosen on the phone, for both devices.
async fn categories(Shared(app): App, Json(body): Json<Categories>) -> Answer {
    let valid = |item: &Category| item.package.len() <= 80 && PACKAGE.is_match(&item.package);
    if body.categories.len() > MAX_RECORDS || !body.categories.iter().all(valid) {
        return Err(Reply::new(StatusCode::BAD_REQUEST, "A category is not valid."));
    }
    for item in &body.categories {
        app.engine.save_rule(RuleKind::App, &item.package, Some(item.state))?;
    }
    Ok(Json(json!({ "stored": body.categories.len() })).into_response())
}

async fn start_session(Shared(app): App, Extension(device): Extension<DeviceId>, Json(body): Json<Value>) -> Answer {
    let minutes = body["duration_minutes"]
        .as_i64()
        .filter(|minutes| FOCUS_MINUTES.contains(minutes))
        .ok_or_else(|| Reply::new(StatusCode::BAD_REQUEST, "Choose one of the available durations."))?;
    // Phones with an earlier version don't send a mode.
    let mode = match &body["mode"] {
        Value::Null => Mode::Apps,
        mode => serde_json::from_value(mode.clone())
            .map_err(|_| Reply::new(StatusCode::BAD_REQUEST, "Choose one of the available session types."))?,
    };
    // Opening a microphone can take a moment, so it must not hold up others.
    let starting = app.clone();
    let started = tokio::task::spawn_blocking(move || starting.speech.start_focus(mode, minutes)).await;
    let started = started.map_err(|_| Reply::new(StatusCode::INTERNAL_SERVER_ERROR, "The session could not start."))?;
    if started.is_ok() && mode.listens() {
        // Nobody at the PC pressed anything, so tell them it is listening.
        let name = app.engine.db.devices()?.into_iter().find(|item| item.id == device.0).map(|item| item.name);
        app.engine.announce(Notice::ListeningFor(name.unwrap_or_else(|| "A phone".into())));
    }
    match started {
        Ok(_) => Ok((StatusCode::CREATED, Json(json!({ "session": session_json(&app.engine)? }))).into_response()),
        Err(Error::Message(message)) => Err(Reply(StatusCode::CONFLICT, message)),
        Err(error) => Err(error.into()),
    }
}

async fn end_session(Shared(app): App) -> Answer {
    match app.engine.end(time::now()) {
        Ok(()) => {
            app.speech.follow(None);
            Ok(Json(json!({ "session": null })).into_response())
        }
        Err(Error::Message(message)) => Err(Reply(StatusCode::NOT_FOUND, message)),
        Err(error) => Err(error.into()),
    }
}

async fn unpair(Shared(app): App, Extension(device): Extension<DeviceId>) -> Answer {
    app.engine.db.remove_device(&device.0)?;
    Ok(Json(json!({ "unpaired": true })).into_response())
}

fn router(app: Arc<Context>) -> Router {
    Router::new()
        .route("/sync/state", get(state))
        .route("/sync/usage", post(usage))
        .route("/sync/categories", post(categories))
        .route("/sync/session/start", post(start_session))
        .route("/sync/session/end", post(end_session))
        .route("/sync/unpair", post(unpair))
        .route_layer(middleware::from_fn_with_state(app.clone(), paired))
        .route("/sync/pair", post(pair))
        .layer(DefaultBodyLimit::max(MAX_BODY_BYTES))
        .layer(middleware::from_fn(local_only))
        .with_state(app)
}

/// This PC's identity, created once. Phones paired with an earlier version
/// trust the same certificate, so it is reused.
fn identity(directory: &Path) -> std::result::Result<(rustls::ServerConfig, String), Box<dyn std::error::Error>> {
    let (cert_path, key_path) = (directory.join("certificate.pem"), directory.join("private-key.pem"));
    if !(cert_path.is_file() && key_path.is_file()) {
        std::fs::create_dir_all(directory)?;
        let mut params = rcgen::CertificateParams::new(vec!["focusai.local".to_string()])?;
        params.distinguished_name.push(rcgen::DnType::CommonName, "FocusAI Desktop");
        let key = rcgen::KeyPair::generate()?;
        let certificate = params.self_signed(&key)?;
        std::fs::write(&key_path, key.serialize_pem())?;
        std::fs::write(&cert_path, certificate.pem())?;
    }
    let certificate = CertificateDer::from_pem_file(&cert_path)?;
    let fingerprint = hex(Sha256::digest(&certificate));
    // Phones on the local network don't offer the newer key exchange this lacks.
    #[expect(deprecated)]
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let config = rustls::ServerConfig::builder_with_provider(provider)
        .with_safe_default_protocol_versions()?
        .with_no_client_auth()
        .with_single_cert(vec![certificate], PrivateKeyDer::from_pem_file(&key_path)?)?;
    Ok((config, fingerprint))
}

/// This PC's private addresses, the one used for the default route first.
fn local_addresses() -> Vec<Ipv4Addr> {
    // Connecting a UDP socket only selects a route; it sends nothing.
    let route = UdpSocket::bind("0.0.0.0:0").and_then(|socket| {
        socket.connect("10.255.255.255:1")?;
        socket.local_addr()
    });
    let mut found: Vec<Ipv4Addr> = Vec::new();
    let others = if_addrs::get_if_addrs().unwrap_or_default();
    for address in route.ok().map(|address| address.ip()).into_iter().chain(others.iter().map(|item| item.ip())) {
        if let IpAddr::V4(address) = address
            && address.is_private()
            && !found.contains(&address)
        {
            found.push(address);
        }
    }
    found.truncate(4);
    found
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct PhoneStatus {
    pub enabled: bool,
    pub devices: Vec<Device>,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Pairing {
    /// An SVG image as a data address.
    pub image: String,
    #[ts(type = "number")]
    pub seconds: u64,
}

struct Running {
    handle: Handle<SocketAddr>,
    fingerprint: String,
    port: u16,
}

pub struct PhoneSync {
    context: Arc<Context>,
    running: Mutex<Option<Running>>,
}

impl PhoneSync {
    pub fn new(engine: Arc<Engine>, speech: Arc<Speech>) -> Self {
        let context = Arc::new(Context { engine, speech, codes: PairingCode::default() });
        PhoneSync { context, running: Mutex::default() }
    }

    fn running(&self) -> MutexGuard<'_, Option<Running>> {
        self.running.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// Must be called from within the async runtime.
    pub fn start(&self, directory: &Path, address: SocketAddr) -> std::result::Result<u16, Box<dyn std::error::Error>> {
        let mut running = self.running();
        if let Some(running) = running.as_ref() {
            return Ok(running.port);
        }
        let (config, fingerprint) = identity(&directory.join("sync"))?;
        // Bind here so a busy port is reported to the user.
        let listener = std::net::TcpListener::bind(address)?;
        listener.set_nonblocking(true)?;
        let port = listener.local_addr()?.port();
        let handle = Handle::new();
        let server =
            axum_server::from_tcp_rustls(listener, RustlsConfig::from_config(Arc::new(config)))?.handle(handle.clone());
        let service = router(self.context.clone()).into_make_service_with_connect_info::<SocketAddr>();
        tokio::spawn(async move {
            if let Err(cause) = server.serve(service).await {
                tracing::warn!("Phone sync stopped: {cause}");
            }
        });
        *running = Some(Running { handle, fingerprint, port });
        Ok(port)
    }

    pub fn stop(&self) {
        *self.context.codes.slot() = None;
        if let Some(running) = self.running().take() {
            running.handle.shutdown();
        }
    }

    pub fn status(&self) -> Result<PhoneStatus> {
        Ok(PhoneStatus { enabled: self.running().is_some(), devices: self.context.engine.db.devices()? })
    }

    pub fn pairing(&self) -> Result<Pairing> {
        let payload = self.payload()?;
        let code = qrcode::QrCode::with_error_correction_level(payload, qrcode::EcLevel::M)
            .map_err(|_| Error::text("The pairing code could not be created."))?;
        let svg = code.render::<qrcode::render::svg::Color>().min_dimensions(240, 240).build();
        let image = format!("data:image/svg+xml;base64,{}", base64::engine::general_purpose::STANDARD.encode(svg));
        Ok(Pairing { image, seconds: CODE_TTL.as_secs() })
    }

    fn payload(&self) -> Result<String> {
        let running = self.running();
        let running = running.as_ref().ok_or_else(|| Error::text("Turn on phone connection first."))?;
        let hosts = local_addresses();
        if hosts.is_empty() {
            return Err(Error::text("Connect this PC to Wi-Fi or a local network first."));
        }
        let name = std::env::var("COMPUTERNAME").unwrap_or_else(|_| "Your PC".into());
        Ok(json!({
            "v": 1, "name": name, "hosts": hosts, "port": running.port,
            "cert": running.fingerprint, "code": self.context.codes.create(),
        })
        .to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::Db;

    fn sync() -> PhoneSync {
        let engine = Arc::new(Engine::new(Db::memory()).unwrap());
        PhoneSync::new(engine.clone(), Arc::new(Speech::new(None, engine)))
    }

    #[test]
    fn a_code_works_once_and_wrong_guesses_cancel_it() {
        let codes = PairingCode::default();
        let code = codes.create();
        assert!(codes.redeem(&code) && !codes.redeem(&code));
        let code = codes.create();
        for _ in 0..MAX_ATTEMPTS {
            assert!(!codes.redeem("wrong"));
        }
        assert!(!codes.redeem(&code));
    }

    #[test]
    fn bad_usage_records_are_refused() {
        let record = |package: &str, started_at_ms, duration_seconds| UsageRecord {
            id: "1".into(),
            package: package.into(),
            label: None,
            started_at_ms,
            duration_seconds,
            state: None,
        };
        assert!(accept(record("com.example.app", 1000, 60), 10_000_000).is_some());
        assert!(accept(record("com.example/../app", 1000, 60), 10_000_000).is_none());
        assert!(accept(record("com.example.app", 10_000_000_000, 60), 10_000_000).is_none());
        assert!(accept(record("com.example.app", 1000, 0), 10_000_000).is_none());
        assert!(accept(record("com.example.app", i64::MAX, 60), 10_000_000).is_none());
    }

    #[test]
    fn only_local_addresses_are_served() {
        for (address, allowed) in
            [("192.168.1.4", true), ("127.0.0.1", true), ("8.8.8.8", false), ("172.32.0.1", false)]
        {
            assert_eq!(on_local_network(address.parse().unwrap()), allowed, "{address}");
        }
    }

    /// Lets the Android app's own client be tested against this service. It
    /// writes a pairing code to a file, then waits for the phone to disconnect.
    #[cfg(debug_assertions)]
    #[tokio::test(flavor = "multi_thread")]
    #[ignore = "waits for PcConnectionTest in the mobile project"]
    async fn serves_the_android_test() {
        let file = std::env::var("FOCUSAI_TEST_PAIRING_FILE").expect("a file to write the pairing code to");
        std::env::var("FOCUSAI_TEST_WAV").expect("a recording, so the real microphone stays off");
        let engine = Arc::new(Engine::new(Db::memory()).unwrap());
        let models = crate::speech::Models { speech: "none".into(), conversation: "none".into() };
        let sync = PhoneSync::new(engine.clone(), Arc::new(Speech::new(Some(models), engine.clone())));
        // Ten minutes of work, which was also a focus session.
        let start = time::now() - chrono::Duration::seconds(620);
        engine.start(crate::db::SessionKind::Focus, Mode::Apps, 25, start).unwrap();
        for second in 0..=600 {
            engine.db.log_activity("code.exe", "", start + chrono::Duration::seconds(second)).unwrap();
        }
        let end = start + chrono::Duration::seconds(600);
        engine.db.close_activity(Some(end)).unwrap();
        engine.end(end).unwrap();

        let folder = tempfile::tempdir().unwrap();
        sync.start(folder.path(), "127.0.0.1:0".parse().unwrap()).unwrap();
        let mut pairing: Value = serde_json::from_str(&sync.payload().unwrap()).unwrap();
        pairing["hosts"] = json!(["127.0.0.1"]);
        std::fs::write(&file, pairing.to_string()).unwrap();
        for _ in 0..900 {
            tokio::time::sleep(std::time::Duration::from_millis(200)).await;
            // The phone starts one session of each kind before it disconnects.
            let sessions = engine.db.sessions_since(start).unwrap().len();
            if sessions == 4 && engine.db.devices().unwrap().is_empty() {
                return;
            }
        }
        panic!("the Android test did not finish");
    }

    /// The whole journey a phone makes, over a real encrypted connection.
    #[tokio::test(flavor = "multi_thread")]
    async fn a_phone_pairs_syncs_and_controls_the_timer() {
        let sync = sync();
        let folder = tempfile::tempdir().unwrap();
        let port = sync.start(folder.path(), "127.0.0.1:0".parse().unwrap()).unwrap();
        let first = sync.running().as_ref().unwrap().fingerprint.clone();
        assert_eq!(identity(&folder.path().join("sync")).unwrap().1, first, "the identity is kept");
        let code = sync.context.codes.create();
        let engine = sync.context.engine.clone();
        let stored = engine.clone();

        tokio::task::spawn_blocking(move || {
            let tls = ureq::tls::TlsConfig::builder().disable_verification(true).build();
            let agent: ureq::Agent =
                ureq::Agent::config_builder().tls_config(tls).http_status_as_error(false).build().into();
            let call = |path: &str, token: &str, body: Value| -> (u16, Value) {
                let mut reply = agent
                    .post(format!("https://127.0.0.1:{port}{path}"))
                    .header("Authorization", format!("Bearer {token}"))
                    .send_json(body)
                    .unwrap();
                (reply.status().as_u16(), reply.body_mut().read_json().unwrap())
            };
            assert_eq!(call("/sync/usage", "", json!({ "records": [] })).0, 401);
            assert_eq!(call("/sync/pair", "", json!({ "code": "wrong", "name": "x" })).0, 403);
            let (status, reply) = call("/sync/pair", "", json!({ "code": code, "name": "Pixel" }));
            assert_eq!(status, 201);
            let token = reply["token"].as_str().unwrap().to_string();

            let started = time::epoch_ms(time::now()) - 60_000;
            let record = json!({ "id": "a", "package": "com.instagram.android", "label": "Instagram",
                "started_at_ms": started, "duration_seconds": 30 });
            for _ in 0..2 {
                assert_eq!(call("/sync/usage", &token, json!({ "records": [record] })), (200, json!({ "stored": 1 })));
            }
            assert_eq!(stored.db.devices().unwrap()[0].usage_allowed, None);
            let mail = json!({ "id": "b", "package": "com.google.android.gm", "label": "Gmail",
                "started_at_ms": started - 90_000, "duration_seconds": 60, "state": "focused" });
            assert_eq!(call("/sync/usage", &token, json!({ "records": [mail], "allowed": true })).0, 200);
            assert_eq!(stored.db.devices().unwrap()[0].usage_allowed, Some(true));
            assert_eq!(stored.db.phone_use(0, i64::MAX).unwrap()[0].state, Some(State::Focused));
            let chosen = json!({ "categories": [{ "package": "com.Slack", "state": "neutral" }] });
            assert_eq!(call("/sync/categories", &token, chosen).0, 200);
            assert_eq!(
                call("/sync/categories", &token, json!({ "categories": [{ "package": "a b", "state": "neutral" }] })).0,
                400
            );
            assert_eq!(call("/sync/session/start", &token, json!({ "duration_minutes": 7 })).0, 400);
            assert_eq!(call("/sync/session/start", &token, json!({ "duration_minutes": 25, "mode": "all" })).0, 400);
            let (status, reply) =
                call("/sync/session/start", &token, json!({ "duration_minutes": 25, "mode": "both" }));
            assert_eq!(status, 409, "this copy has no voice models");
            assert!(reply["error"].as_str().unwrap().contains("voice models"));
            let (status, reply) = call("/sync/session/start", &token, json!({ "duration_minutes": 25 }));
            assert_eq!((status, reply["session"]["type"].as_str()), (201, Some("focus")));
            assert_eq!(call("/sync/session/start", &token, json!({ "duration_minutes": 25 })).0, 409);

            let state: Value = agent
                .get(format!("https://127.0.0.1:{port}/sync/state"))
                .header("Authorization", format!("Bearer {token}"))
                .call()
                .unwrap()
                .body_mut()
                .read_json()
                .unwrap();
            assert!(state["session"]["remaining_ms"].as_i64().unwrap() > 1_490_000);
            assert_eq!(state["phone"]["during_focus"]["opens"], 0);
            assert_eq!(state["categories"], json!({ "com.slack": "neutral" }));
            assert_eq!((&state["modes"], &state["session"]["mode"]), (&json!(["apps"]), &json!("apps")));
            assert_eq!((&state["desktop"]["score"], &state["coach"]["summary"]), (&Value::Null, &json!("")));

            assert_eq!(call("/sync/session/end", &token, json!({})).0, 200);
            assert_eq!(call("/sync/session/end", &token, json!({})).0, 404);
            assert_eq!(call("/sync/unpair", &token, json!({})).0, 200);
            assert_eq!(call("/sync/usage", &token, json!({ "records": [] })).0, 401);
        })
        .await
        .unwrap();
        assert!(engine.db.devices().unwrap().is_empty());
        sync.stop();
    }
}
