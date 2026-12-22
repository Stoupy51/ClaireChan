package dev.stoupy.clairechan.bridge;

import com.google.gson.JsonObject;
import com.mojang.blaze3d.systems.RenderSystem;
import com.mojang.renderpearl.api.buffers.GpuBuffer;
import com.mojang.renderpearl.api.buffers.GpuBufferSlice;
import com.mojang.renderpearl.api.textures.GpuTexture;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import net.minecraft.client.Minecraft;

/**
 * What the window shows, filmed into an MP4 by ffmpeg at the speed of the game, the way a screen recorder does it: at the end of each frame
 * rendered into a video slot of its own (1/fps s), the GPU copies the frame into one of a few reused buffers, whose bytes reach ffmpeg in one
 * block. Each frame fills the video up to the slot of the moment it was rendered, never of the moment it arrived: arrival times jitter, and
 * stamping by them doubled and dropped frames at random. ffmpeg flips the image, which the GPU stores bottom row first.
 * The game renders unlimited and without vsync meanwhile, then gets its settings back.
 */
public record Recording(
	Process ffmpeg, ExecutorService writer, Path path, long startNanos, long periodNanos, AtomicLong lastSlot, AtomicLong written,
	ArrayBlockingQueue<GpuBuffer> buffers, ArrayBlockingQueue<byte[]> frames, int width, int height, int frameLimit, boolean vsync
) {
	/** The frame rate of the copy made beside a faster recording, which plays and shares anywhere. */
	static final int SHARE_FPS = 60;
	/** Bitrate of a video at up to SHARE_FPS frames a second; a faster one gets twice as much. */
	static final int BITRATE_MBPS = 8;
	/** The frame limit option's value for unlimited. */
	static final int UNLIMITED = 260;
	/** GPU copies in flight at once; a frame finding none free is skipped. */
	static final int GPU_BUFFERS = 3;
	/** Frames waiting for ffmpeg at once; past them a frame is skipped, so a slow encoder never piles up memory. */
	static final int BACKLOG = 6;

	/** The recording running, touched only by the client thread and the stop route. */
	static volatile Recording current;

	/** Starts filming at body.fps frames a second, 60 by default. */
	static JsonObject start(JsonObject body) {
		if (current != null) {
			return Bridge.error("Already recording.");
		}
		Minecraft client = Minecraft.getInstance();
		int fps = body.has("fps") ? body.get("fps").getAsInt() : 60;
		int width = client.gameRenderer.mainRenderTarget().width;
		int height = client.gameRenderer.mainRenderTarget().height;
		Path path = client.gameDirectory.toPath().resolve("recordings").resolve(LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyy-MM-dd_HH.mm.ss")) + ".mp4");
		Process ffmpeg;
		try {
			Files.createDirectories(path.getParent());
			ffmpeg = new ProcessBuilder(
				"ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb0", "-s", width + "x" + height, "-framerate", String.valueOf(fps), "-i", "-",
				"-vf", "vflip", "-c:v", "h264_nvenc", "-b:v", (fps > SHARE_FPS ? 2 * BITRATE_MBPS : BITRATE_MBPS) + "M", "-pix_fmt", "yuv420p", path.toString()
			).redirectErrorStream(true).redirectOutput(path.resolveSibling("ffmpeg.log").toFile()).start();
		} catch (IOException e) {
			return Bridge.error("Cannot start ffmpeg: " + e);
		}

		ArrayBlockingQueue<GpuBuffer> buffers = new ArrayBlockingQueue<>(GPU_BUFFERS);
		ArrayBlockingQueue<byte[]> frames = new ArrayBlockingQueue<>(BACKLOG);
		for (int i = 0; i < GPU_BUFFERS; i++) {
			buffers.add(RenderSystem.getDevice().createBuffer(() -> "Recording buffer", GpuBuffer.USAGE_MAP_READ | GpuBuffer.USAGE_COPY_DST, (long) width * height * 4));
		}
		for (int i = 0; i < BACKLOG; i++) {
			frames.add(new byte[width * height * 4]);
		}
		current = new Recording(
			ffmpeg, Executors.newSingleThreadExecutor(), path, System.nanoTime(), 1_000_000_000L / fps, new AtomicLong(-1), new AtomicLong(),
			buffers, frames, width, height, client.options.framerateLimit().get(), client.options.enableVsync().get()
		);
		client.options.framerateLimit().set(UNLIMITED);
		client.options.enableVsync().set(false);
		return Bridge.ok();
	}

	/** Called on the render thread once each frame is drawn. */
	public static void onFrame() {
		Recording recording = current;
		if (recording != null) {
			// The bridge's keys and clicks bypass GLFW, so without this the game drops to 30 fps after a minute of no real input.
			Minecraft.getInstance().getFramerateLimitTracker().onInputReceived();
			recording.capture();
		}
	}

	/** Has the GPU copy this frame, unless an earlier frame already took its slot or no buffer is free. */
	void capture() {
		long slot = (System.nanoTime() - startNanos) / periodNanos;
		if (slot <= lastSlot.get()) {
			return;
		}
		GpuTexture texture = Minecraft.getInstance().gameRenderer.mainRenderTarget().getColorTexture();
		if (texture == null || texture.getWidth(0) != width || texture.getHeight(0) != height) {
			return;
		}
		GpuBuffer buffer = buffers.poll();
		if (buffer == null) {
			return;
		}
		byte[] pixels = frames.poll();
		if (pixels == null) {
			buffers.add(buffer);
			return;
		}
		lastSlot.set(slot);
		RenderSystem.getDevice().createCommandEncoder().copyTextureToBuffer(texture, buffer, 0L, 0);
		RenderSystem.queueFencedTask(() -> {
			try (GpuBufferSlice.MappedView view = buffer.map(true, false)) {
				view.data().get(0, pixels);
			}
			writer.execute(() -> write(pixels, slot));
			// Last, as the stop route takes a returned buffer for a frame the writer already has.
			buffers.add(buffer);
		});
	}

	/** Writes the frame over every slot up to its own, at least once; a slot no frame took shows the frame before it. */
	void write(byte[] pixels, long slot) {
		try {
			do {
				ffmpeg.getOutputStream().write(pixels);
			} while (written.incrementAndGet() <= slot);
		} catch (IOException ffmpegExited) {
			// ffmpeg.log says why, and the stop route reports its exit code.
		}
		frames.add(pixels);
	}

	static CompletableFuture<JsonObject> stop() {
		Recording recording = current;
		if (recording == null) {
			return CompletableFuture.completedFuture(Bridge.error("Not recording."));
		}
		current = null;
		Minecraft client = Minecraft.getInstance();
		client.execute(() -> {
			client.options.framerateLimit().set(recording.frameLimit);
			client.options.enableVsync().set(recording.vsync);
		});
		return CompletableFuture.supplyAsync(() -> {
			try {
				// Each buffer comes back once its copy is done, however slow the game renders.
				for (int i = 0; i < GPU_BUFFERS; i++) {
					GpuBuffer buffer = recording.buffers.take();
					client.execute(buffer::close);
				}
				recording.writer.shutdown();
				recording.writer.awaitTermination(5, TimeUnit.SECONDS);
				OutputStream input = recording.ffmpeg.getOutputStream();
				input.close();
				int code = recording.ffmpeg.waitFor();
				if (code != 0) {
					return Bridge.error("ffmpeg exited with " + code + ", see " + recording.path.resolveSibling("ffmpeg.log"));
				}
				JsonObject result = new JsonObject();
				result.addProperty("path", recording.path.toAbsolutePath().toString());
				if (recording.periodNanos >= 1_000_000_000L / SHARE_FPS) {
					return result;
				}
				Path shared = recording.path.resolveSibling(recording.path.getFileName().toString().replace(".mp4", "_" + SHARE_FPS + "fps.mp4"));
				int sharedCode = new ProcessBuilder(
					"ffmpeg", "-y", "-loglevel", "error", "-i", recording.path.toString(),
					"-vf", "fps=" + SHARE_FPS, "-c:v", "h264_nvenc", "-b:v", BITRATE_MBPS + "M", "-pix_fmt", "yuv420p", shared.toString()
				).redirectErrorStream(true).redirectOutput(recording.path.resolveSibling("ffmpeg.log").toFile()).start().waitFor();
				if (sharedCode != 0) {
					return Bridge.error("ffmpeg exited with " + sharedCode + " making the " + SHARE_FPS + " fps copy, see " + recording.path.resolveSibling("ffmpeg.log"));
				}
				result.addProperty("shared", shared.toAbsolutePath().toString());
				return result;
			} catch (IOException | InterruptedException e) {
				return Bridge.error(e.toString());
			}
		});
	}
}
