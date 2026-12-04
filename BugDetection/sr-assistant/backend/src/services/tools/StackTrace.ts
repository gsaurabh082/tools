export interface StackFrame {
  className: string;
  method: string;
  file: string;
  line: number;
  /** Simple class name (no package / inner-class suffix) – used to locate the source file. */
  simpleClass: string;
}

const FRAME = /at\s+([\w$.]+)\.([\w$<>]+)\(([\w$]+\.(?:java|kt|groovy)):(\d+)\)/g;
const EXCEPTION = /^\s*(?:Caused by:\s*)?([a-zA-Z_][\w.]*(?:Exception|Error))(?::\s*(.*))?$/gm;

/** Extract Java stack frames, de-duplicated, in order of appearance. */
export function parseStackTrace(text: string): StackFrame[] {
  const seen = new Set<string>();
  const frames: StackFrame[] = [];
  for (const m of text.matchAll(FRAME)) {
    const [, className, method, file, line] = m;
    const key = `${className}.${method}:${line}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const simple = className.split('.').pop()!.split('$')[0];
    frames.push({ className, method, file, line: Number(line), simpleClass: simple });
  }
  return frames;
}

export interface ExceptionInfo { type: string; message: string }

export function parseExceptions(text: string): ExceptionInfo[] {
  return [...text.matchAll(EXCEPTION)].map((m) => ({ type: m[1], message: (m[2] ?? '').trim() })).slice(0, 10);
}

const FRAMEWORK = /^(java|javax|jakarta|jdk|sun|com\.sun|org\.(springframework|hibernate|jboss|wildfly|apache|jgroups|xnio|dcm4che\d*)|io\.undertow|com\.fasterxml|org\.postgresql|oracle|org\.slf4j|ch\.qos)\b/;

/** Frames that belong to application code rather than JDK/framework internals. */
export function appFrames(frames: StackFrame[]): StackFrame[] {
  return frames.filter((f) => !FRAMEWORK.test(f.className) && !/\$\$|\.generated\./.test(f.className));
}
