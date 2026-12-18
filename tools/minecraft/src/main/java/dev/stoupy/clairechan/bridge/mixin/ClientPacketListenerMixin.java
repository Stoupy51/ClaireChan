package dev.stoupy.clairechan.bridge.mixin;

import com.llamalad7.mixinextras.injector.ModifyExpressionValue;
import net.minecraft.client.multiplayer.ClientPacketListener;
import org.objectweb.asm.Opcodes;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;

/** Makes the insecure chat warning look already seen at login, so the "Chat messages can't be verified" toast never shows. */
@Mixin(ClientPacketListener.class)
public class ClientPacketListenerMixin {
	@ModifyExpressionValue(
		method = "handleLogin",
		at = @At(value = "FIELD", target = "Lnet/minecraft/client/multiplayer/ClientPacketListener;seenInsecureChatWarning:Z", opcode = Opcodes.GETFIELD)
	)
	private boolean skipInsecureChatWarning(boolean seenWarning) {
		return true;
	}
}
