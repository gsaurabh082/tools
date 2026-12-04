import { Router, Request, Response } from 'express';
import multer from 'multer';
import { loadSettings } from '../config/settings';
import { analyzeSR, ProgressEvent } from '../services/analyzer/Orchestrator';
import { listAnalyses, loadAnalysis } from '../services/analyzer/AnalysisStore';
import { SRInput } from '../types';

const router = Router();
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 5 * 1024 * 1024 } });
const uploads = upload.fields([
  { name: 'prdFile', maxCount: 1 },
  { name: 'logsFile', maxCount: 1 },
]);

const KEY_RE = /^[A-Z][A-Z0-9]+-\d+$/;

function parseSR(req: Request): SRInput {
  const body = req.body as Record<string, string>;
  const files = req.files as Record<string, Express.Multer.File[]> | undefined;
  const jiraKey = body.jiraKey?.trim().toUpperCase() || undefined;
  if (jiraKey && !KEY_RE.test(jiraKey)) {
    throw Object.assign(new Error(`Invalid Jira key: ${jiraKey}`), { status: 400 });
  }
  const sr: SRInput = {
    jiraKey,
    title:             body.title             || undefined,
    description:       body.description       || undefined,
    customerImpact:    body.customerImpact    || undefined,
    stepsToReproduce:  body.stepsToReproduce  || undefined,
    expectedBehavior:  body.expectedBehavior  || undefined,
    actualBehavior:    body.actualBehavior    || undefined,
    logsOrStackTrace:  body.logsOrStackTrace  || undefined,
    prdDocument:       body.prdDocument       || undefined,
    codeSnippets:      body.codeSnippets      || undefined,
    dbSchema:          body.dbSchema          || undefined,
    environment:       (body.environment as SRInput['environment']) || 'unknown',
    additionalContext: body.additionalContext || undefined,
  };
  if (files?.prdFile?.[0])  sr.prdDocument      = files.prdFile[0].buffer.toString('utf-8');
  if (files?.logsFile?.[0]) sr.logsOrStackTrace = files.logsFile[0].buffer.toString('utf-8');
  return sr;
}

const flag = (req: Request, name: string): boolean => String((req.body as Record<string, string>)[name] ?? '') === 'true';
const isQuick = (req: Request): boolean => flag(req, 'quick');
const isOffline = (req: Request): boolean => flag(req, 'offline');

// Blocking: returns the full analysis as JSON.
router.post('/', uploads, async (req: Request, res: Response) => {
  const ac = new AbortController();
  res.on('close', () => { if (!res.writableEnded) ac.abort(); });
  res.json(await analyzeSR(parseSR(req), loadSettings(), { signal: ac.signal, quick: isQuick(req), skipJira: isOffline(req) }));
});

// Streaming: Server-Sent Events with live tool-call progress, then the final result.
router.post('/stream', uploads, async (req: Request, res: Response) => {
  let sr: SRInput;
  try {
    sr = parseSR(req);
  } catch (e) {
    res.status(400).json({ error: (e as Error).message });
    return;
  }
  res.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'Cache-Control': 'no-cache, no-transform',
    Connection: 'keep-alive',
  });
  const send = (event: string, data: unknown) => res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  const ac = new AbortController();
  res.on('close', () => { if (!res.writableEnded) ac.abort(); });

  try {
    const result = await analyzeSR(sr, loadSettings(), {
      signal: ac.signal,
      quick: isQuick(req),
      skipJira: isOffline(req),
      onProgress: (e: ProgressEvent) => send(e.type, e.type === 'tool' ? e.call : { message: e.message }),
    });
    send('result', result);
  } catch (e) {
    send('error', { error: (e as Error).message });
  }
  res.end();
});

router.get('/history', (req: Request, res: Response) => {
  res.json(listAnalyses(typeof req.query.jiraKey === 'string' ? req.query.jiraKey : undefined));
});

router.get('/history/:id', (req: Request, res: Response) => {
  const a = loadAnalysis(String(req.params.id));
  if (!a) { res.status(404).json({ error: 'Analysis not found' }); return; }
  res.json(a);
});

export default router;
