import { invoke } from "@tauri-apps/api/core";
import type { Day } from "../bindings/Day";
import type { Insights } from "../bindings/Insights";
import type { Listening } from "../bindings/Listening";
import type { Live } from "../bindings/Live";
import type { Pairing } from "../bindings/Pairing";
import type { PhoneStatus } from "../bindings/PhoneStatus";
import type { Preferences } from "../bindings/Preferences";
import type { Recent } from "../bindings/Recent";
import type { Rule } from "../bindings/Rule";
import type { SessionLog } from "../bindings/SessionLog";
import type { State } from "../bindings/State";
import type { Target } from "../bindings/Target";
import type { VoiceSummary } from "../bindings/VoiceSummary";

/** Ask the Rust side for something. Its errors are already written for people. */
async function call<T>(command: string, values?: Record<string, unknown>): Promise<T> {
  try {
    return await invoke<T>(command, values);
  } catch (error) {
    throw new Error(typeof error === "string" ? error : "FocusAI is not responding. Try opening it again.", { cause: error });
  }
}

export const api = {
  live: () => call<Live>("live"),
  day: () => call<Day>("day"),
  insights: () => call<Insights>("insights"),
  recent: () => call<Recent[]>("recent"),
  sessions: () => call<SessionLog>("sessions"),
  startFocus: (minutes: number) => call<Live>("start_session", { focus: true, minutes }),
  startBreak: () => call<Live>("start_session", { focus: false, minutes: 5 }),
  endSession: () => call<Live>("end_session"),
  clearFinished: () => call<Live>("clear_finished"),
  answerSuggestion: (id: number, accepted: boolean) => call<Live>("answer_suggestion", { id, accepted }),
  preferences: () => call<Preferences>("preferences"),
  savePreferences: (values: Preferences) => call<Preferences>("save_preferences", {
    monitoring: values.monitoring, retentionDays: values.retention_days, focusMinutes: values.focus_minutes,
  }),
  rules: () => call<Rule[]>("rules"),
  saveRule: (rule: Target, state: State | null) => call<Rule[]>("save_rule", { kind: rule.kind, pattern: rule.pattern, state }),
  startup: () => call<boolean>("startup"),
  setStartup: (enabled: boolean) => call<boolean>("set_startup", { enabled }),
  export: () => call<string>("export"),
  deleteActivity: () => call<number>("delete_activity"),
  phone: () => call<PhoneStatus>("phone"),
  setPhoneSync: (enabled: boolean) => call<PhoneStatus>("set_phone_sync", { enabled }),
  pairPhone: () => call<Pairing>("pair_phone"),
  removePhone: (id: string) => call<PhoneStatus>("remove_phone", { id }),
  voiceAvailable: () => call<boolean>("voice_available"),
  voiceStart: () => call<null>("voice_start"),
  voiceLevel: () => call<Listening>("voice_level"),
  voiceStop: () => call<string>("voice_stop"),
  voiceCancel: () => call<null>("voice_cancel"),
  voiceAnalyse: (text: string) => call<VoiceSummary>("voice_analyse", { text }),
};

export const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));
