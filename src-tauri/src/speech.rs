//! Listens to conversations during a voice session, entirely on this PC.
//!
//! The microphone is on from the start of the session to its end. Sound is held
//! in memory until a pause, turned into words, judged, and dropped. Only how
//! long people talked, and whether it was about work, is kept.

use std::any::Any;
use std::path::PathBuf;
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, channel};
use std::sync::{Arc, LazyLock, Mutex, MutexGuard};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, SampleFormat, SizedSample};
use regex::Regex;
use serde::Serialize;
use ts_rs::TS;
use whisper_rs::{FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters};

use crate::classify::State;
use crate::conversation::Judge;
use crate::db::{Mode, Session, SessionKind};
use crate::engine::{Engine, Error, Result};
use crate::history::Span;
use crate::time;

const SAMPLE_RATE: usize = 16_000;
/// Loudness is measured this many times a second.
const FRAMES: usize = 10;
/// A piece of conversation ends at a pause after 12 seconds, or at 30.
const PIECE_SECONDS: usize = 12;
const MAX_PIECE_SECONDS: usize = 30;
const PAUSE_FRAMES: usize = 8;
/// Less talk than this in a piece is not worth turning into words.
const MIN_TALK_FRAMES: usize = 10;
/// Sound waiting to be judged. More than this means the PC can't keep up.
const MAX_WAITING_SECONDS: usize = 180;
const RETRY: Duration = Duration::from_secs(10);

static NOTES: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*").unwrap());

const NO_MICROPHONE: &str = "Your microphone could not be opened. Check that one is connected and that \
    Windows Settings > Privacy & security > Microphone allows desktop apps. You can also start without voice.";

#[derive(Clone, Debug, Default, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Listening {
    pub listening: bool,
    /// Loudness from 0 to 1.
    pub level: f32,
}

#[derive(Default)]
struct Heard {
    /// Mono sound at the microphone's own rate.
    samples: Vec<f32>,
    rate: usize,
    level: f32,
    /// The microphone was unplugged or taken away.
    lost: bool,
}

impl Heard {
    fn add(&mut self, sound: impl Iterator<Item = f32>) {
        let before = self.samples.len();
        self.samples.extend(sound);
        let block = &self.samples[before..];
        let power = block.iter().map(|sample| sample * sample).sum::<f32>() / block.len().max(1) as f32;
        self.level = (power.sqrt() * 6.0).sqrt().min(1.0);
        if before >= MAX_WAITING_SECONDS * self.rate {
            self.samples.truncate(before);
        }
    }
}

struct Microphone {
    session: i64,
    heard: Arc<Mutex<Heard>>,
    thread: JoinHandle<()>,
    /// Dropping this closes the microphone.
    _stop: Sender<()>,
}

pub struct Models {
    pub speech: PathBuf,
    pub conversation: PathBuf,
}

struct Loaded {
    words: WhisperContext,
    judge: Judge,
}

struct Listener {
    models: Option<Models>,
    loaded: Mutex<Option<Loaded>>,
    engine: Arc<Engine>,
}

pub struct Speech {
    listener: Arc<Listener>,
    microphone: Mutex<Option<Microphone>>,
    failed: Mutex<Option<Instant>>,
}

fn lock<T>(value: &Mutex<T>) -> MutexGuard<'_, T> {
    value.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Average neighbouring samples down to 16 kHz, which also softens aliasing.
fn resample(samples: &[f32], rate: usize) -> Vec<f32> {
    if rate == SAMPLE_RATE || rate == 0 {
        return samples.to_vec();
    }
    let step = rate as f64 / SAMPLE_RATE as f64;
    (0..(samples.len() as f64 / step) as usize)
        .map(|index| {
            let from = (index as f64 * step) as usize;
            let to = (((index + 1) as f64 * step) as usize).clamp(from + 1, samples.len().max(from + 1));
            let part = &samples[from.min(samples.len())..to.min(samples.len())];
            part.iter().sum::<f32>() / part.len().max(1) as f32
        })
        .collect()
}

/// Join the pieces and drop notes such as [BLANK_AUDIO] or (typing).
fn tidy(text: &str) -> String {
    let text = NOTES.replace_all(text, " ").split_whitespace().collect::<Vec<_>>().join(" ");
    if text.chars().any(char::is_alphanumeric) { text } else { String::new() }
}

/// How loud each tenth of a second is.
fn loudness(samples: &[f32], rate: usize) -> Vec<f32> {
    let power = |frame: &[f32]| (frame.iter().map(|sample| sample * sample).sum::<f32>() / frame.len() as f32).sqrt();
    samples.chunks_exact((rate / FRAMES).max(1)).map(power).collect()
}

/// Which frames hold a voice: those that stand out from the room's own noise.
fn voiced(loudness: &[f32]) -> Vec<bool> {
    let mut sorted = loudness.to_vec();
    sorted.sort_by(f32::total_cmp);
    let room = sorted.get(sorted.len() / 10).copied().unwrap_or(0.0);
    let limit = (room * 2.5).max(0.006);
    loudness.iter().map(|level| *level > limit).collect()
}

/// How many samples make up the next piece, once there is a good place to cut.
fn piece(samples: &[f32], rate: usize) -> Option<usize> {
    let seconds = samples.len() / rate.max(1);
    if seconds >= MAX_PIECE_SECONDS {
        return Some(MAX_PIECE_SECONDS * rate);
    }
    let paused = || voiced(&loudness(samples, rate)).iter().rev().take(PAUSE_FRAMES).all(|voice| !voice);
    (seconds >= PIECE_SECONDS && paused()).then_some(samples.len())
}

fn open<T>(
    device: &cpal::Device,
    config: cpal::StreamConfig,
    heard: Arc<Mutex<Heard>>,
) -> std::result::Result<cpal::Stream, cpal::Error>
where
    T: SizedSample,
    f32: FromSample<T>,
{
    let channels = usize::from(config.channels).max(1);
    let trouble = heard.clone();
    device.build_input_stream(
        config,
        move |data: &[T], _: &_| {
            lock(&heard).add(
                data.chunks_exact(channels)
                    .map(|frame| frame.iter().map(|sample| f32::from_sample_(*sample)).sum::<f32>() / channels as f32),
            );
        },
        move |error| {
            tracing::warn!("The microphone reported a problem: {:?}", error.kind());
            if matches!(error.kind(), cpal::ErrorKind::DeviceNotAvailable | cpal::ErrorKind::StreamInvalidated) {
                lock(&trouble).lost = true;
            }
        },
        None,
    )
}

/// Open the microphone. It closes when the result is dropped.
fn open_microphone(heard: &Arc<Mutex<Heard>>) -> Option<Box<dyn Any>> {
    #[cfg(debug_assertions)]
    if let Some(path) = std::env::var_os("FOCUSAI_TEST_WAV") {
        return play(PathBuf::from(path), heard);
    }
    let device = cpal::default_host().default_input_device()?;
    let supported = device.default_input_config().ok()?;
    let format = supported.sample_format();
    let config: cpal::StreamConfig = supported.into();
    lock(heard).rate = config.sample_rate as usize;
    let stream = match format {
        SampleFormat::F32 => open::<f32>(&device, config, heard.clone()),
        SampleFormat::I16 => open::<i16>(&device, config, heard.clone()),
        SampleFormat::I32 => open::<i32>(&device, config, heard.clone()),
        _ => return None,
    };
    let stream = stream.inspect_err(|cause| tracing::warn!("The microphone could not be opened: {cause}")).ok()?;
    stream.play().ok()?;
    Some(Box::new(stream))
}

/// A 16 kHz mono WAV file's sound.
#[cfg(any(test, debug_assertions))]
fn read_wav(path: &std::path::Path) -> Option<Vec<f32>> {
    let bytes = std::fs::read(path).ok()?;
    Some(bytes.get(44..)?.as_chunks().0.iter().map(|b| f32::from(i16::from_le_bytes(*b)) / 32768.0).collect())
}

/// Stand in for the microphone with a recording, to try things out.
#[cfg(debug_assertions)]
fn play(path: PathBuf, heard: &Arc<Mutex<Heard>>) -> Option<Box<dyn Any>> {
    let sound = read_wav(&path)?;
    lock(heard).rate = SAMPLE_RATE;
    let heard = Arc::downgrade(heard);
    std::thread::spawn(move || {
        for block in sound.chunks(SAMPLE_RATE / FRAMES) {
            let Some(heard) = heard.upgrade() else { return };
            lock(&heard).add(block.iter().copied());
            drop(heard);
            std::thread::sleep(Duration::from_millis(1000 / FRAMES as u64));
        }
    });
    Some(Box::new(()))
}

impl Listener {
    /// Own the microphone on one thread until told to stop.
    fn listen(&self, session: i64, heard: Arc<Mutex<Heard>>, ready: Sender<bool>, stop: Receiver<()>) {
        let microphone = open_microphone(&heard);
        let _ = ready.send(microphone.is_some());
        if microphone.is_none() {
            return;
        }
        while let Err(RecvTimeoutError::Timeout) = stop.recv_timeout(Duration::from_millis(500)) {
            if lock(&heard).lost {
                break;
            }
            self.next_piece(session, &heard, false);
        }
        drop(microphone);
        while self.next_piece(session, &heard, true) {}
    }

    /// Judge the next piece of sound, if it is ready. At the end, take the rest.
    fn next_piece(&self, session: i64, heard: &Mutex<Heard>, over: bool) -> bool {
        let (sound, rate, end) = {
            let mut heard = lock(heard);
            let rate = heard.rate.max(1);
            let rest = || Some(heard.samples.len()).filter(|count| over && *count > 0);
            let Some(count) = piece(&heard.samples, rate).or_else(rest) else { return false };
            let sound: Vec<f32> = heard.samples.drain(..count).collect();
            let waiting = heard.samples.len() as i64 * 1000 / rate as i64;
            (sound, rate, time::now() - chrono::Duration::milliseconds(waiting))
        };
        let voices = voiced(&loudness(&sound, rate));
        if voices.iter().filter(|voice| **voice).count() < MIN_TALK_FRAMES {
            return true;
        }
        let first = voices.iter().position(|voice| *voice).unwrap_or(0);
        let last = voices.iter().rposition(|voice| *voice).unwrap_or(0) + 1;
        let began = end - chrono::Duration::milliseconds(sound.len() as i64 * 1000 / rate as i64);
        let at = |frame: usize| began + chrono::Duration::milliseconds((frame * 1000 / FRAMES) as i64);
        match self.judge(&resample(&sound, rate)) {
            Ok(Some(state)) => {
                if let Err(cause) = self.engine.hear(session, Span { start: at(first), end: at(last), state }) {
                    tracing::error!("A conversation could not be saved: {cause}");
                }
            }
            Ok(None) => {}
            Err(cause) => tracing::warn!("A conversation could not be judged: {cause}"),
        }
        true
    }

    /// What this sound was about, or nothing if there were no words in it.
    fn judge(&self, audio: &[f32]) -> std::result::Result<Option<State>, Box<dyn std::error::Error + Send + Sync>> {
        let mut loaded = lock(&self.loaded);
        if loaded.is_none() {
            let models = self.models.as_ref().ok_or("The voice models are missing.")?;
            *loaded = Some(Loaded {
                words: WhisperContext::new_with_params(&models.speech, WhisperContextParameters::default())?,
                judge: Judge::load(&models.conversation)?,
            });
        }
        let Some(Loaded { words, judge }) = loaded.as_ref() else { return Ok(None) };
        let text = transcribe(words, audio)?;
        if text.is_empty() { Ok(None) } else { judge.judge(&text).map(Some) }
    }
}

fn transcribe(context: &WhisperContext, audio: &[f32]) -> std::result::Result<String, whisper_rs::WhisperError> {
    let mut state = context.create_state()?;
    let mut params = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
    // This runs beside someone's work, so leave most of the PC to them.
    let threads = std::thread::available_parallelism().map_or(4, |count| count.get());
    params.set_n_threads((threads / 2).clamp(1, 4) as i32);
    params.set_language(Some("en"));
    params.set_print_progress(false);
    params.set_print_realtime(false);
    params.set_print_special(false);
    params.set_print_timestamps(false);
    // Whisper reads 30 seconds (1500 steps) at a time; less sound needs less.
    params.set_audio_ctx((audio.len() / SAMPLE_RATE * 50 + 128).clamp(768, 1500) as i32);
    state.full(params, audio)?;
    let parts = state.as_iter().filter_map(|part| part.to_str_lossy().ok().map(|text| text.into_owned()));
    Ok(tidy(&parts.collect::<Vec<_>>().join(" ")))
}

impl Speech {
    pub fn new(models: Option<Models>, engine: Arc<Engine>) -> Self {
        let listener = Arc::new(Listener { models, loaded: Mutex::default(), engine });
        Speech { listener, microphone: Mutex::default(), failed: Mutex::default() }
    }

    pub fn available(&self) -> bool {
        self.listener.models.is_some()
    }

    /// Start a focus session, with the microphone if its mode needs one.
    pub fn start_focus(&self, mode: Mode, minutes: i64) -> Result<Session> {
        let engine = &self.listener.engine;
        let session = engine.start(SessionKind::Focus, mode, minutes, time::now())?;
        if mode.listens()
            && let Err(cause) = self.listen(session.id)
        {
            engine.discard(session.id)?;
            return Err(cause);
        }
        Ok(session)
    }

    /// Turn the microphone on for a session. Doing it again changes nothing.
    pub fn listen(&self, session: i64) -> Result<()> {
        if !self.available() {
            return Err(Error::text("The voice models are missing. Reinstall FocusAI, or start without voice."));
        }
        let mut microphone = lock(&self.microphone);
        if microphone.as_ref().is_some_and(|open| open.session == session && !open.thread.is_finished()) {
            return Ok(());
        }
        *microphone = None;
        let heard = Arc::new(Mutex::new(Heard::default()));
        let ((ready, opened), (stop, stopped)) = (channel(), channel());
        let (listener, sound) = (self.listener.clone(), heard.clone());
        let thread = std::thread::spawn(move || listener.listen(session, sound, ready, stopped));
        if !opened.recv().unwrap_or(false) {
            return Err(Error::text(NO_MICROPHONE));
        }
        *microphone = Some(Microphone { session, heard, thread, _stop: stop });
        self.listener.engine.set_microphone(true);
        Ok(())
    }

    /// Keep the microphone on exactly while a voice session runs. Called every
    /// second, so it also recovers when a microphone is plugged back in.
    pub fn follow(&self, session: Option<i64>) {
        let Some(session) = session else {
            *lock(&self.microphone) = None;
            *lock(&self.failed) = None;
            return self.listener.engine.set_microphone(false);
        };
        if lock(&self.failed).is_some_and(|at| at.elapsed() < RETRY) {
            return;
        }
        let failed = self.listen(session).is_err();
        *lock(&self.failed) = failed.then(Instant::now);
        self.listener.engine.set_microphone(!failed);
    }

    pub fn level(&self) -> Listening {
        let microphone = lock(&self.microphone);
        microphone.as_ref().map_or_else(Listening::default, |open| Listening {
            listening: !open.thread.is_finished(),
            level: lock(&open.heard).level,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::{Db, Mode, SessionKind};

    #[test]
    fn sound_is_resampled_to_the_right_length() {
        let second: Vec<f32> =
            (0..48_000).map(|n| (n as f32 * 440.0 * std::f32::consts::TAU / 48_000.0).sin()).collect();
        let result = resample(&second, 48_000);
        assert_eq!(result.len(), SAMPLE_RATE);
        let crossings = result.windows(2).filter(|pair| pair[0] <= 0.0 && pair[1] > 0.0).count();
        assert!((438..=441).contains(&crossings), "still 440 Hz, got {crossings}");
        assert_eq!(resample(&second[..8000], 8000).len(), SAMPLE_RATE);
        assert!(resample(&[], 44_100).is_empty());
    }

    #[test]
    fn notes_are_not_words() {
        assert_eq!(tidy(" [BLANK_AUDIO] (typing) *coughs* "), "");
        assert_eq!(tidy(" Hello  [noise] there. "), "Hello there.");
        assert_eq!(tidy(" ... "), "");
    }

    /// A voice for `talk` seconds, broken up like speech, then a quiet room.
    fn sound(talk: usize, quiet: usize) -> Vec<f32> {
        let rate = 1000;
        let level = |n: usize| if n < talk * rate && n % 500 < 400 { 0.1 } else { 0.001 };
        (0..(talk + quiet) * rate).map(|n| if n % 2 == 0 { level(n) } else { -level(n) }).collect()
    }

    #[test]
    fn sound_is_cut_at_pauses() {
        assert_eq!(piece(&sound(5, 2), 1000), None, "too short");
        assert_eq!(piece(&sound(14, 0), 1000), None, "still talking");
        assert_eq!(piece(&sound(14, 1), 1000), Some(15_000));
        assert_eq!(piece(&sound(40, 0), 1000), Some(30_000), "long talk is cut anyway");
        let count = |sound: &[f32]| voiced(&loudness(sound, 1000)).iter().filter(|voice| **voice).count();
        assert_eq!(count(&sound(0, 15)), 0);
        assert!(count(&sound(10, 5)) >= 80);
        let fan: Vec<f32> = (0..15_000).map(|n| if n % 2 == 0 { 0.05 } else { -0.05 }).collect();
        assert_eq!(count(&fan), 0, "steady noise is not a voice");
    }

    /// Run with a WAV path in FOCUSAI_TEST_WAV, "work" or "chat" in
    /// FOCUSAI_TEST_TOPIC, and both models' paths.
    #[test]
    #[ignore = "needs the models and a recording"]
    fn a_recording_changes_the_score() {
        let path = |name| PathBuf::from(std::env::var_os(name).unwrap());
        let engine = Arc::new(Engine::new(Db::memory()).unwrap());
        let models = Models { speech: path("FOCUSAI_SPEECH_MODEL"), conversation: path("FOCUSAI_CONVERSATION_MODEL") };
        let speech = Speech::new(Some(models), engine.clone());
        let began = time::now() - chrono::Duration::minutes(5);
        let id = engine.start(SessionKind::Focus, Mode::Voice, 25, began).unwrap().id;
        // Twice, because a score needs a minute.
        let samples = read_wav(&path("FOCUSAI_TEST_WAV")).unwrap().repeat(2);
        let heard = Mutex::new(Heard { samples, rate: SAMPLE_RATE, ..Default::default() });
        let started = Instant::now();
        while speech.listener.next_piece(id, &heard, true) {}
        let live = engine.live();
        println!("{:?} in {:.1?}, score {:?}", live.talk, started.elapsed(), live.score);
        let work = std::env::var("FOCUSAI_TEST_TOPIC").unwrap() == "work";
        assert_eq!(live.score.unwrap() > 70, work);
    }
}
