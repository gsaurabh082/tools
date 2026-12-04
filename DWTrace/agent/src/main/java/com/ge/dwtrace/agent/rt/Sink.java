package com.ge.dwtrace.agent.rt;

import java.io.IOException;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.LocalDate;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * Appends JSON lines to a daily file from one daemon thread. Callers only {@link #offer}: a full queue drops the line and
 * counts it, so tracing can never block or slow DoseWatch. A failing writer disables the sink instead of affecting DoseWatch.
 */
public final class Sink implements AutoCloseable {

	private static final Logger LOGGER = Logger.getLogger(Sink.class.getName());

	private final Path directory;
	private final long maxBytes;
	private final String filePrefix;
	private final BlockingQueue<String> queue;
	private final Thread writer;
	private final AtomicLong dropped = new AtomicLong();
	private final AtomicLong written = new AtomicLong();
	private volatile boolean failed;
	private volatile boolean closed;

	public Sink(Path directory, int queueCapacity, long maxBytes, String filePrefix) {
		this.directory = directory;
		this.maxBytes = maxBytes;
		this.filePrefix = filePrefix;
		this.queue = new ArrayBlockingQueue<>(Math.max(1, queueCapacity));
		this.writer = new Thread(this::drain, "dwtrace-" + filePrefix + "writer");
		this.writer.setDaemon(true);
		this.writer.start();
	}

	/** Never blocks, never throws. Returns false when the line was dropped. */
	public boolean offer(String jsonLine) {
		if (failed || closed || jsonLine == null || jsonLine.isEmpty() || !queue.offer(jsonLine)) {
			dropped.incrementAndGet();
			return false;
		}
		return true;
	}

	public long dropped() {
		return dropped.get();
	}

	public long written() {
		return written.get();
	}

	public boolean isFailed() {
		return failed;
	}

	private void drain() {
		Writer out = null;
		LocalDate day = null;
		int part = 0;
		long size = 0;
		try {
			Files.createDirectories(directory);
			while (true) {
				String line = queue.poll(1, TimeUnit.SECONDS);
				if (line == null) {
					if (out != null) {
						out.flush();
					}
					if (closed) {
						return;
					}
					continue;
				}
				LocalDate today = LocalDate.now();
				boolean rolledOver = out != null && maxBytes > 0 && size >= maxBytes;
				if (out == null || !today.equals(day) || rolledOver) {
					part = today.equals(day) ? part + 1 : 0;
					day = today;
					if (out != null) {
						out.close();
					}
					Path file = directory.resolve(filePrefix + day + (part == 0 ? "" : "-" + part) + ".jsonl");
					out = Files.newBufferedWriter(file, StandardCharsets.UTF_8, StandardOpenOption.CREATE, StandardOpenOption.APPEND);
					size = Files.size(file);
				}
				out.write(line);
				out.write("\n");
				size += line.length() + 1L;
				written.incrementAndGet();
			}
		} catch (IOException | RuntimeException e) {
			failed = true;
			LOGGER.log(Level.WARNING, "DWTrace trace writer stopped after an error ({0}); tracing is disabled for this JVM",
					e.getClass().getSimpleName());
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
		} finally {
			if (out != null) {
				try {
					out.close();
				} catch (IOException e) {
					LOGGER.log(Level.FINE, "Ignoring close failure of the trace file", e);
				}
			}
		}
	}

	@Override
	public void close() throws InterruptedException {
		closed = true;
		writer.join(TimeUnit.SECONDS.toMillis(5));
	}
}
