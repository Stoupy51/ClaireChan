package dev.stoupy.clairechan.bridge.mixin;

import java.util.List;
import java.util.UUID;
import net.minecraft.client.resources.DefaultPlayerSkin;
import net.minecraft.core.ClientAsset;
import net.minecraft.core.UUIDUtil;
import net.minecraft.resources.Identifier;
import net.minecraft.world.entity.player.PlayerModelType;
import net.minecraft.world.entity.player.PlayerSkin;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Gives the offline test players named ClaireChan the ClaireChan skin instead of a random default one. */
@Mixin(DefaultPlayerSkin.class)
public class DefaultPlayerSkinMixin {
	@Inject(method = "get(Ljava/util/UUID;)Lnet/minecraft/world/entity/player/PlayerSkin;", at = @At("HEAD"), cancellable = true)
	private static void useClaireSkin(UUID profileId, CallbackInfoReturnable<PlayerSkin> cir) {
		List<UUID> claireIds = List.of("ClaireChan", "ClaireChan2", "ClaireChan3").stream().map(UUIDUtil::createOfflinePlayerUUID).toList();
		if (!claireIds.contains(profileId)) {
			return;
		}
		Identifier texture = Identifier.fromNamespaceAndPath("clairechan", "entity/player/minecraft_skin");
		cir.setReturnValue(new PlayerSkin(new ClientAsset.ResourceTexture(texture), null, null, PlayerModelType.SLIM, true));
	}
}
