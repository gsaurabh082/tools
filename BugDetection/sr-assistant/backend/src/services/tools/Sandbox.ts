import * as fs from 'fs';
import * as path from 'path';

/** Directories never traversed or read. */
export const SKIP_DIRS = new Set([
  'node_modules', '.git', 'target', 'dist', 'build', '.mvn', '.idea', '.vscode', '__pycache__', 'out',
]);

const DENY_FILE = /(^\.env)|\.(pem|key|p12|pfx|jks|keystore|crt)$|(^|[\\/])(secrets?|credentials?)[^\\/]*$|id_rsa/i;
const TEXT_EXT = new Set([
  '.java', '.xml', '.sql', '.properties', '.yml', '.yaml', '.json', '.md', '.txt', '.ts', '.tsx', '.js',
  '.html', '.css', '.sh', '.bat', '.ps1', '.gradle', '.kt', '.py', '.cfg', '.conf', '.log', '.csv', '.jsp',
]);

export const MAX_FILE_BYTES = 1_000_000;

export class SandboxError extends Error {}

/**
 * Confines all file access to a single workspace root (read-only).
 * Rejects path escapes (including via symlinks), secrets, and build/vendor dirs.
 */
export class Sandbox {
  readonly root: string;

  constructor(root: string) {
    if (!root) throw new SandboxError('Workspace path is not configured');
    this.root = path.resolve(root);
    if (!fs.existsSync(this.root)) throw new SandboxError(`Workspace path not found: ${this.root}`);
  }

  /** Resolve a workspace-relative (or absolute-inside-root) path; throws if it escapes or is denied. */
  resolve(p: string): string {
    const abs = path.resolve(this.root, p || '.');
    this.assertInside(abs);
    const segments = path.relative(this.root, abs).split(path.sep).filter(Boolean);
    if (segments.some((s) => SKIP_DIRS.has(s))) throw new SandboxError(`Path is excluded: ${p}`);
    if (DENY_FILE.test(path.basename(abs))) throw new SandboxError(`Access denied (sensitive file): ${p}`);
    if (fs.existsSync(abs)) this.assertInside(fs.realpathSync(abs));
    return abs;
  }

  rel(abs: string): string {
    return path.relative(this.root, abs).split(path.sep).join('/');
  }

  isReadableFile(abs: string): boolean {
    if (DENY_FILE.test(path.basename(abs))) return false;
    if (!TEXT_EXT.has(path.extname(abs).toLowerCase())) return false;
    try {
      const st = fs.statSync(abs);
      return st.isFile() && st.size <= MAX_FILE_BYTES;
    } catch {
      return false;
    }
  }

  /** Depth-first walk of readable text files under `start`; callback returns false to stop. */
  walk(start: string, cb: (abs: string) => boolean): void {
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(start, { withFileTypes: true });
    } catch {
      return;
    }
    entries.sort((a, b) => a.name.localeCompare(b.name));
    for (const e of entries) {
      const full = path.join(start, e.name);
      if (e.isSymbolicLink()) continue;
      if (e.isDirectory()) {
        if (SKIP_DIRS.has(e.name)) continue;
        if (!this.walkInner(full, cb)) return;
      } else if (e.isFile() && this.isReadableFile(full)) {
        if (!cb(full)) return;
      }
    }
  }

  private walkInner(dir: string, cb: (abs: string) => boolean): boolean {
    let stopped = false;
    this.walk(dir, (f) => {
      const r = cb(f);
      if (!r) stopped = true;
      return r;
    });
    return !stopped;
  }

  private assertInside(abs: string): void {
    const rel = path.relative(this.root, abs);
    if (rel.startsWith('..') || path.isAbsolute(rel)) {
      throw new SandboxError('Path escapes the workspace root');
    }
  }
}
