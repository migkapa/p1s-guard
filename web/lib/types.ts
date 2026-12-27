export type Feedback = "right" | "false_alarm" | "missed";

export type Check = {
  id: string;
  at: number;
  status: "ok" | "failing" | "no_print" | "unclear";
  problem: string;
  confidence: number;
  reason: string;
  seen?: string;
  model?: string;
  alerted?: boolean;
  layer?: number | null;
  layers?: number | null;
  file?: string | null;
  feedback?: Feedback;
};

export type Settings = {
  interval_s: number;
  bad_checks_needed: number;
  min_confidence: number;
  provider: string;
};

export type Status = {
  running: boolean;
  printer?: string | null;
  printer_linked?: boolean;
  progress?: {
    file: string | null;
    layer: number | null;
    layers: number | null;
    percent: number | null;
    minutes_left: number | null;
  } | null;
  watching?: boolean;
  checking?: boolean;
  next_check?: number | null;
  trouble?: string;
  provider?: string;
  model?: string;
  providers?: string[];
  auto_pause?: boolean;
  settings?: Omit<Settings, "provider">;
};
