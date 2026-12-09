// Keeps the page's shell for a start without network, and lets the API and the WebSockets go straight to the hub
const SHELL = "claire-v79";
// A permission request carries its tool, which the notification words in the device's language
const ASKS = (self.navigator.language || "en").toLowerCase().startsWith("fr") ? "Demande une permission : {0}" : "Asks for a permission: {0}";
const FILES = [
	"/", "/static/style.css", "/static/bricolage.woff2", "/manifest.webmanifest", "/face.png", "/favicon.ico",
	"/static/icon-192.png", "/static/icon-512.png", "/static/maskable-192.png", "/static/maskable-512.png",
	"/static/js/asks.js", "/static/js/attachments.js", "/static/js/context.js", "/static/js/conversations.js",
	"/static/js/dom.js", "/static/js/hub.js", "/static/js/i18n.js", "/static/js/i18n/en.js",
	"/static/js/i18n/fr.js", "/static/js/machines.js", "/static/js/main.js", "/static/js/markdown.js",
	"/static/js/messages.js", "/static/js/settings.js", "/static/js/state.js", "/static/js/steps.js",
	"/static/js/thread.js", "/static/js/usage.js", "/static/js/voice.js",
];

self.addEventListener("install", (event) => {
	event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(FILES)));
	self.skipWaiting();
});

self.addEventListener("activate", (event) => {
	event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== SHELL).map((key) => caches.delete(key)))));
	self.clients.claim();
});

// A reply or a permission request while the page is not in front: a notification, which opens its conversation
self.addEventListener("push", (event) => {
	const message = event.data ? event.data.json() : {};
	event.waitUntil(
		self.clients.matchAll({ type: "window" }).then((windows) => {
			if (windows.some((client) => client.visibilityState === "visible")) return undefined;
			return self.registration.showNotification(message.title || "Claire", {
				body: message.tool ? ASKS.replace("{0}", message.tool) : message.body || "",
				tag: message.conversation,
				icon: "/face.png",
				badge: "/static/icon-192.png",
				data: { conversation: message.conversation },
			});
		}),
	);
});

self.addEventListener("notificationclick", (event) => {
	event.notification.close();
	const url = `/#conversation=${encodeURIComponent(event.notification.data?.conversation || "")}`;
	event.waitUntil(
		self.clients.matchAll({ type: "window" }).then((windows) => {
			const open = windows[0];
			if (!open) return self.clients.openWindow(url);
			open.postMessage({ kind: "open", conversation: event.notification.data?.conversation || "" });
			return open.focus();
		}),
	);
});

self.addEventListener("fetch", (event) => {
	const url = new URL(event.request.url);
	if (event.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) {
		return;
	}
	// The network first, past the browser's cache so that a page never mixes two versions, the shell when the hub is out of reach.
	// Only a good answer replaces the kept copy, never the error of a hub that restarts.
	event.respondWith(
		fetch(event.request, { cache: "no-cache" })
			.then((response) => {
				if (response.ok) {
					const copy = response.clone();
					caches.open(SHELL).then((cache) => cache.put(event.request, copy));
				}
				return response;
			})
			.catch(() => caches.match(event.request).then((cached) => cached || caches.match("/"))),
	);
});
