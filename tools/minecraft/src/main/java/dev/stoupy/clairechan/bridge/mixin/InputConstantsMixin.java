package dev.stoupy.clairechan.bridge.mixin;

import com.mojang.blaze3d.platform.InputConstants;
import com.mojang.blaze3d.platform.Window;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** Never grabs nor warps the OS cursor: SDL's relative mode clips the cursor of the whole session, so a client on the hidden desktop trapped the user's mouse in an invisible window. */
@Mixin(InputConstants.class)
public class InputConstantsMixin {
	@Inject(method = "grabMouse", at = @At("HEAD"), cancellable = true)
	private static void keepCursorFree(Window window, double xpos, double ypos, CallbackInfo ci) {
		ci.cancel();
	}

	@Inject(method = "releaseMouse", at = @At("HEAD"), cancellable = true)
	private static void leaveCursorAlone(Window window, double xpos, double ypos, CallbackInfo ci) {
		ci.cancel();
	}
}
