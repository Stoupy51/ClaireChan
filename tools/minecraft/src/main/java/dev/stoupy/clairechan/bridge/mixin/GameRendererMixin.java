package dev.stoupy.clairechan.bridge.mixin;

import dev.stoupy.clairechan.bridge.Recording;
import net.minecraft.client.renderer.GameRenderer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** Hands each finished frame, HUD and screens included, to the recording before it reaches the window. */
@Mixin(GameRenderer.class)
public class GameRendererMixin {
	@Inject(method = "render", at = @At("TAIL"))
	private void recordFrame(CallbackInfo ci) {
		Recording.onFrame();
	}
}
