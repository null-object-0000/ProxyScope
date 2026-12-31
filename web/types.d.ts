type Sample = [number, number | null, number | null, number | boolean];
interface NodeQuality {
  network?: {
    available: number;
    latency: number;
    jitter: number | null;
    count: number;
  };
  stability?: number;
  evening?: number[];
  daytime?: number[];
}
interface QualityNode {
  profile: string;
  name: string;
  tests: Sample[];
  activity: number[][];
  live?: number[];
  quality: NodeQuality;
  label?: string;
  q?: ReturnType<typeof quality>[];
  warn?: boolean;
  peak?: number[];
}
interface Health {
  settings: Record<string, number | string | boolean>;
  usage: { day: number; month: number };
  events: [number, string][];
}
interface Snapshot {
  profiles: Record<string, string>;
  status: Record<string, { online: boolean }>;
  nodes: QualityNode[];
  health: Health;
}
interface Member {
  factor?: number;
  name: string;
  is_real: boolean;
  delay: number | null;
}
interface Group {
  name: string;
  type: string;
  now: string;
  leaf: string;
  chain: string[];
  nodes: Member[];
  real_count: number;
}
interface SpeedHistory {
  up?: number;
  down?: number;
  pu?: number;
  pd?: number;
  ts?: number;
  up_sample?: number;
  down_sample?: number;
  up_ts?: number;
  down_ts?: number;
  tu?: number;
  td?: number;
  sample?: number;
}
interface LiveConnection {
  process: string;
  network: string;
  port: string;
  source_port: string;
  rule_payload: string;
  start: string;
  id: string;
  host: string;
  node: string;
  chains: string[];
  rule: string;
  upload: number;
  download: number;
  up_rate: number;
  down_rate: number;
}
interface Measurement {
  ok: boolean;
  saved: boolean;
  node: string;
  error?: string;
  up_bps: number;
  down_bps: number;
  payload_bytes: number;
}
interface Comparison {
  running: boolean;
  error: boolean;
  message: string;
  attempts: number;
  limit: number;
  charged: number;
  skipped: string[];
  results: (Measurement & {
    label: string;
    stage: "latency" | "quick" | "light" | "full" | "repeat";
    delay: number;
    rounds: number;
  })[];
}
interface Subscription {
  id: string;
  label: string;
  nodes: string[];
}
interface Preview {
  count: number;
  probes: number;
  limit: number;
  reserved: number;
  full: number;
  unknown: number;
  groups: { label: string; count: number }[];
}
