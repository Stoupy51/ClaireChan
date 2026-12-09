// Claire's PWA: her conversations on the hub, a thread per conversation, push to talk transcribed by the hub
const $ = (id) => document.getElementById(id);
const TOKEN_KEY = "claire.token";
const SPEAK_KEY = "claire.speak";
const CURRENT_KEY = "claire.current";
const PLACES_KEY = "claire.places";
const ZONE_KEY = "claire.zone";
const SECONDS_KEY = "claire.seconds";
const MEASURE_KEY = "claire.measure";
const LANG_KEY = "claire.lang";
const CONTEXT_KEY = "claire.context-choice";
const CHILDREN_KEY = "claire.children";
const RETRY_MS = [1000, 2000, 5000, 10000];
const MIN_RECORDING_MS = 400;
const UPDATE_CHECK_MS = 5 * 60 * 1000;

// Her words on the phone, in the language the settings pick, else the device's: French for fr*, English otherwise.
// Both sides carry the same keys, `{0}` standing for a value
const LANG = (load(LANG_KEY) || navigator.language || "en").toLowerCase().startsWith("fr") ? "fr" : "en";
const LOCALE = LANG === "fr" ? "fr-FR" : navigator.language || "en-US";
const TEXT = {
	en: {
		assistant: "Assistant",
		voiceBadge: "The conversation Claire talks to on the PC, the one push to talk goes to",
		newConversation: "New conversation",
		conversations: "Conversations",
		hubSettings: "Hub settings",
		accountUsage: "Account usage",
		listen: "Attach the PC's assistant to it",
		unlisten: "Detach the PC's assistant from it, which will open a new conversation",
		rename: "Rename the conversation",
		more: "More",
		delete: "Delete the conversation",
		attach: "Attach an image",
		attachTitle: "Attach an image (or paste, or drag and drop images, files and folders)",
		writeTo: "Write to Claire",
		writeToChild: "Write to the sister session",
		writeToTitle: "Write to Claire, paste an image, or hold the microphone to talk",
		holdToTalk: "Hold to talk",
		stop: "Stop",
		stopTitle: "Stop what she is doing",
		send: "Send",
		back: "Back to the conversations",
		thisDevice: "On this device",
		speak: "Read the replies aloud",
		notify: "Notify me of her replies",
		timeZone: "Time zone",
		language: "Language",
		deviceLanguage: "The device's",
		seconds: "Show the seconds of the times",
		measure: "Characters a line",
		reload: "Reload the page",
		hub: "Hub",
		address: "Address",
		herTools: "Her tools",
		toolsUnknown: "The PC has not told its tools yet.",
		toolsOffline: "The PC is off: its tools as of {0}, read only.",
		pcOff: "The PC is off: its tools change only while it is connected.",
		machines: "Machines",
		forget: "Sign this device out, revoking its token",
		hello: "Hello",
		pairBefore: "Paste this device's token, given by ",
		pairAfter: ", or scan its QR code.",
		token: "Token",
		enter: "Enter",
		imagePreview: "Image preview",
		close: "Close",
		sentImage: "Sent image",
		attachedImage: "Attached image",
		removeImage: "Remove the image",
		deviceZone: "The device's ({0})",
		runCommand: "Runs a command: {0}",
		read: "Reads {0}",
		write: "Writes {0}",
		edit: "Edits {0}",
		grep: "Searches the code for \"{0}\"",
		glob: "Looks for files {0}",
		webFetch: "Reads the page {0}",
		webSearch: "Searches the web for \"{0}\"",
		agent: "Starts an agent: {0}",
		todo: "Updates her task list",
		loadTools: "Loads tools",
		claireAction: "Claire action: {0}",
		tool: "Tool {0}: {1}",
		ranCommand: "ran a command",
		ranCommands: "ran {0} commands",
		readFile: "read {0}",
		readFiles: "read {0} files",
		editedFile: "edited {0}",
		editedFiles: "edited {0} files",
		searchedOnce: "searched the code",
		searched: "searched the code {0} times",
		webOnce: "browsed the web",
		web: "browsed the web {0} times",
		ranAgent: "ran an agent",
		ranAgents: "ran {0} agents",
		used: "used {0}",
		usedTimes: "used {0} {1} times",
		failedCount: "{0} failed",
		toolFailed: "Failed",
		toolImage: "Picture from a tool",
		previousImage: "Previous picture",
		nextImage: "Next picture",
		noConnection: "No connection to the hub: try again in a moment.",
		whichMachine: "On which machine?",
		noMachineHint: "No machine connected: turn on the PC or the server.",
		badImage: "This image can't be read.",
		notLocated: "Not found on the PC, drop it from a File Explorer window: {0}",
		noFolderUpload: "A folder can't be sent to the server: zip it and drop the archive ({0}).",
		uploadFailed: "{0} wasn't sent: {1}",
		noFiles: "Files can only be dropped into a conversation on the PC or the server.",
		copy: "Copy",
		showMore: "Show more",
		showLess: "Show less",
		corrected: "corrected",
		correctedAs: "Corrected",
		heardAs: "Heard",
		copied: "Copied",
		copyFailed: "Unable",
		renamePrompt: "New name of the conversation",
		deleteConfirm: "Delete \"{0}\" and its history?",
		machineOf: "Machine of the conversation",
		disconnected: "Disconnected",
		noMachine: "No machine connected",
		moveConfirm: "Move \"{0}\" to {1}? She resumes it there whole from its copy, which reads it all again without the cache, or with its history when there is no copy. Its folders, MCP tools and running tasks stay behind.",
		moved: "Moved from {0} to {1}, resumed whole from its copy.",
		movedHistory: "Moved from {0} to {1}, with its history only: no whole copy of it was on the hub.",
		movedFolder: "It now works in {0}.",
		movedServers: "Tools that may be missing there: {0}.",
		takeover: "{0} is away: this conversation may go on on {1}, from its copy.",
		contextEstimated: "estimated from the session's transcript",
		working: "working",
		fresh: "new",
		noMessages: "No message yet.",
		loading: "Loading...",
		whatAbout: "What do you want to talk about?",
		failed: "The request failed: {0}",
		died: "Claude Code stopped: the next request starts it again.",
		queuedHeld: "Told to the PC: goes out at the next step",
		queuedWaiting: "Waiting: goes out at the next step",
		queuedAway: "Waiting for {0} to come back",
		awayNote: "{0} is offline: what you send waits for it to come back, nothing goes elsewhere.",
		lateTitle: "{0} is still offline: your messages wait for it, nothing was sent elsewhere.",
		keepWaiting: "Keep waiting",
		cancelWaiting: "Cancel the messages",
		moveTo: "Move to {0}",
		images: "{0} attached images",
		oneImage: "1 attached image",
		cancel: "Cancel",
		asks: "Claire asks for your approval: {0}",
		allowConfirm: "Allow {0} for real, from this phone?\n\n{1}",
		seeAll: "See all",
		seeLess: "See less",
		moreArguments: "{0} more arguments",
		toolRun: "Run a command",
		toolPowerShell: "Run a PowerShell command",
		toolEdit: "Edit a file",
		toolWrite: "Write a file",
		toolRead: "Read a file",
		toolNotebook: "Edit a notebook",
		toolFetch: "Fetch a web page",
		toolSearch: "Search the web",
		toolAgent: "Start an agent",
		toolQuestions: "Ask you questions",
		chatAboutIt: "Chat about this",
		yes: "Yes",
		no: "No",
		account: "Account",
		fiveHours: "5 h",
		week: "Week",
		weekOpus: "Week, Opus",
		weekSonnet: "Week, Sonnet",
		micRefused: "The microphone is refused: allow it in the site settings.",
		heardNothing: "I heard nothing.",
		transcriptionFailed: "The transcription failed.",
		noNotifications: "This browser gets no notifications. On iPhone, add Claire to the home screen first.",
		notificationsFailed: "Notifications could not be turned on.",
		stopped: "Stopped.",
		compacted: "Conversation compacted.",
		noRunner: "No machine is connected.",
		pictureUnreadable: "A picture could not be read.",
		turnRunning: "It runs a turn: move it once done.",
		consumption: "Consumption",
		span: "Period",
		lastDays: "Last {0} days",
		inAll: "In all",
		turns: "Turns",
		tokensRead: "Tokens read",
		readFromCache: "of which from the cache",
		tokensWritten: "Tokens written",
		apiCost: "API equivalent cost",
		apiCostNote: "What these tokens would cost through the API: on a subscription, a way to compare, not a bill.",
		workTime: "Working time",
		byDay: "By day",
		byConversation: "By conversation",
		byModel: "By model, account and machine",
		backgroundAgents: "Background agents",
		agentCount: "Agents",
		largestContext: "Largest context",
		agentsByDay: "Agents by day",
		agentsByModel: "Agents by model",
		agentsByConversation: "Agents by conversation or sister session",
		modelName: "Model",
		effortName: "Effort",
		defaultModel: "Default model",
		defaultEffort: "Default effort",
		earlierAgents: "Before tracking by conversation",
		context: "Context",
		heavy: "heavy",
		heavyNote: "Above {0} tokens, each step reads it all again: going on in a new conversation costs less and resumes faster.",
		heavyContext: "This conversation now carries {0} tokens of context: going on in a new one would cost less and resume faster.",
		noUsage: "Nothing recorded over this period yet.",
		peakDay: "Most on {1}: {0} tokens read.",
		usageFailed: "The consumption could not be loaded: {0}.",
		hubDown: "the hub did not answer",
		tokenRefused: "The hub refused this device's token: it was revoked or replaced. Get a new one with clairechan-hub pair.",
		offline: "The hub is unreachable: this device keeps trying. Check that Tailscale or the VPN reaches it.",
		removedConversation: "Deleted conversation",
		loadFailed: "The conversation could not be loaded ({0}): open it again in a moment.",
		fromAgent: "Message from an agent",
		views: "Views",
		conversation: "Conversation",
		graph: "Graph",
		settings: "Settings",
		contextUsed: "{0}% used",
		contextWaiting: "Known once she answers in this conversation.",
		mcpToolsLoaded: "MCP tools",
		mcpToolsDeferred: "MCP tools (deferred)",
		customAgents: "Custom agents",
		category_messages: "Messages",
		category_fixed: "System, tools and memory",
		category_system_tools: "System tools",
		category_memory_files: "Memory files",
		category_skills: "Skills",
		category_mcp_tools: "MCP tools",
		category_system_prompt: "System prompt",
		category_mcp_instructions: "MCP server instructions",
		category_custom_agents: "Custom agents",
		category_autocompact_buffer: "Autocompact buffer",
		category_compact_buffer: "Compact buffer",
		category_free_space: "Free space",
		category_used: "Used",
		category_mcp_tools_deferred: "MCP tools (deferred)",
		category_system_tools_deferred: "System tools (deferred)",
		category_since_last_update: "Since last update",
		fromSession: "From the session {0}",
		fromAnotherSession: "From another session",
		fromTask: "Background task",
		fromChild: "Sister session",
		childSessions: "Sister sessions",
		childSession: "Sister session",
		childSessionTitle: "A sister session Claire started in the background for a task: it is read here, and answered from the PC",
		childRunning: "running",
		childDone: "done",
		childFailed: "failed",
		childCount: "{0} running",
		childHidden: "{0} more",
		childBrief: "Brief from Claire",
		childPrompt: "Told to the sister session",
		childFailedNote: "The sister session failed before its end: its report may be missing.",
	},
	fr: {
		assistant: "Assistant",
		voiceBadge: "La conversation à laquelle parle Claire sur le PC, celle du push to talk",
		newConversation: "Nouvelle conversation",
		conversations: "Conversations",
		hubSettings: "Paramètres du hub",
		accountUsage: "Usage des comptes",
		listen: "Y attacher l'assistant du PC",
		unlisten: "En détacher l'assistant du PC, qui ouvrira une nouvelle conversation",
		rename: "Renommer la conversation",
		more: "Plus",
		delete: "Supprimer la conversation",
		attach: "Joindre une image",
		attachTitle: "Joindre une image (ou coller, ou glisser-déposer images, fichiers et dossiers)",
		writeTo: "Écris à Claire",
		writeToChild: "Écris à la session sœur",
		writeToTitle: "Écris à Claire, colle une image, ou maintiens le micro pour parler",
		holdToTalk: "Maintenir pour parler",
		stop: "Arrêter",
		stopTitle: "Arrêter ce qu'elle fait",
		send: "Envoyer",
		back: "Retour aux conversations",
		thisDevice: "Sur cet appareil",
		speak: "Lire les réponses à voix haute",
		notify: "Me notifier de ses réponses",
		timeZone: "Fuseau horaire",
		language: "Langue",
		deviceLanguage: "Celle de l'appareil",
		seconds: "Afficher les secondes des heures",
		measure: "Caractères par ligne",
		reload: "Recharger la page",
		hub: "Hub",
		address: "Adresse",
		herTools: "Ses outils",
		toolsUnknown: "Le PC n'a pas encore donné ses outils.",
		toolsOffline: "Le PC est éteint : ses outils au {0}, en lecture seule.",
		pcOff: "Le PC est éteint : ses outils ne changent que quand il est connecté.",
		machines: "Machines",
		forget: "Déconnecter cet appareil, en révoquant son jeton",
		hello: "Bonjour",
		pairBefore: "Colle le jeton de cet appareil, donné par ",
		pairAfter: ", ou scanne son QR code.",
		token: "Jeton",
		enter: "Entrer",
		imagePreview: "Aperçu de l'image",
		close: "Fermer",
		sentImage: "Image envoyée",
		attachedImage: "Image jointe",
		removeImage: "Retirer l'image",
		deviceZone: "Celui de l'appareil ({0})",
		runCommand: "Lance une commande : {0}",
		read: "Lit {0}",
		write: "Écrit {0}",
		edit: "Modifie {0}",
		grep: "Cherche « {0} » dans le code",
		glob: "Cherche les fichiers {0}",
		webFetch: "Lit la page {0}",
		webSearch: "Cherche sur le web « {0} »",
		agent: "Lance un agent : {0}",
		todo: "Met à jour sa liste de tâches",
		loadTools: "Charge des outils",
		claireAction: "Action de Claire : {0}",
		tool: "Outil {0} : {1}",
		ranCommand: "1 commande lancée",
		ranCommands: "{0} commandes lancées",
		readFile: "{0} lu",
		readFiles: "{0} fichiers lus",
		editedFile: "{0} modifié",
		editedFiles: "{0} fichiers modifiés",
		searchedOnce: "1 recherche dans le code",
		searched: "{0} recherches dans le code",
		webOnce: "1 accès au web",
		web: "{0} accès au web",
		ranAgent: "1 agent lancé",
		ranAgents: "{0} agents lancés",
		used: "{0} utilisé",
		usedTimes: "{0} utilisé {1} fois",
		failedCount: "{0} en échec",
		toolFailed: "Échec",
		toolImage: "Image d'un outil",
		previousImage: "Image précédente",
		nextImage: "Image suivante",
		noConnection: "Pas de connexion au hub : réessaie dans un instant.",
		whichMachine: "Sur quelle machine ?",
		noMachineHint: "Aucune machine connectée : allume le PC ou le serveur.",
		badImage: "Cette image ne peut pas être lue.",
		notLocated: "Introuvable sur le PC, dépose-le depuis une fenêtre de l'Explorateur : {0}",
		noFolderUpload: "Un dossier ne peut pas être envoyé au serveur : compresse-le et dépose l'archive ({0}).",
		uploadFailed: "{0} n'a pas été envoyé : {1}",
		noFiles: "On ne peut déposer de fichiers que dans une conversation sur le PC ou le serveur.",
		copy: "Copier",
		showMore: "Voir plus",
		showLess: "Voir moins",
		corrected: "corrigé",
		correctedAs: "Corrigé",
		heardAs: "Entendu",
		copied: "Copié",
		copyFailed: "Impossible",
		renamePrompt: "Nouveau nom de la conversation",
		deleteConfirm: "Supprimer « {0} » et son historique ?",
		machineOf: "Machine de la conversation",
		disconnected: "Déconnectée",
		noMachine: "Aucune machine connectée",
		moveConfirm: "Passer « {0} » sur {1} ? Elle la reprend là-bas en entier depuis sa copie, qu'elle relit sans le cache, ou avec son historique faute de copie. Ses dossiers, outils MCP et tâches en cours restent sur place.",
		moved: "Passée de {0} à {1}, reprise en entier depuis sa copie.",
		movedHistory: "Passée de {0} à {1} avec son historique seulement : le hub n'en avait pas de copie entière.",
		movedFolder: "Elle travaille maintenant dans {0}.",
		movedServers: "Outils qui peuvent manquer là-bas : {0}.",
		takeover: "{0} est absent : cette conversation peut continuer sur {1}, depuis sa copie.",
		contextEstimated: "estimé d'après la transcription de la session",
		working: "travaille",
		fresh: "nouveau",
		noMessages: "Pas encore de message.",
		loading: "Chargement...",
		whatAbout: "De quoi veux-tu parler ?",
		failed: "La demande a échoué : {0}",
		died: "Claude Code s'est arrêté : la prochaine demande le relance.",
		queuedHeld: "Dit au PC : partira à la prochaine étape",
		queuedWaiting: "En attente : partira à la prochaine étape",
		queuedAway: "En attente du retour de {0}",
		awayNote: "{0} est hors ligne : ce que tu envoies attendra son retour, rien ne part ailleurs.",
		lateTitle: "{0} est toujours hors ligne : tes messages l'attendent, rien n'est parti ailleurs.",
		keepWaiting: "Continuer d'attendre",
		cancelWaiting: "Annuler les messages",
		moveTo: "Passer sur {0}",
		images: "{0} images jointes",
		oneImage: "1 image jointe",
		cancel: "Annuler",
		asks: "Claire demande ton accord : {0}",
		allowConfirm: "Autoriser vraiment {0}, depuis ce téléphone ?\n\n{1}",
		seeAll: "Voir tout",
		seeLess: "Réduire",
		moreArguments: "{0} autres arguments",
		toolRun: "Lancer une commande",
		toolPowerShell: "Lancer une commande PowerShell",
		toolEdit: "Modifier un fichier",
		toolWrite: "Écrire un fichier",
		toolRead: "Lire un fichier",
		toolNotebook: "Modifier un notebook",
		toolFetch: "Lire une page web",
		toolSearch: "Chercher sur le web",
		toolAgent: "Lancer un agent",
		toolQuestions: "Te poser des questions",
		chatAboutIt: "En discuter",
		yes: "Oui",
		no: "Non",
		account: "Compte",
		fiveHours: "5 h",
		week: "Semaine",
		weekOpus: "Semaine, Opus",
		weekSonnet: "Semaine, Sonnet",
		micRefused: "Le micro est refusé : autorise-le dans les réglages du site.",
		heardNothing: "Je n'ai rien entendu.",
		transcriptionFailed: "La transcription a échoué.",
		noNotifications: "Ce navigateur ne reçoit pas de notifications. Sur iPhone, ajoute d'abord Claire à l'écran d'accueil.",
		notificationsFailed: "Les notifications n'ont pas pu être activées.",
		stopped: "Arrêté.",
		compacted: "Conversation compactée.",
		noRunner: "Aucune machine n'est connectée.",
		pictureUnreadable: "Une image n'a pas pu être lue.",
		turnRunning: "Elle exécute un tour : déplace-la une fois fini.",
		consumption: "Consommation",
		span: "Période",
		lastDays: "{0} derniers jours",
		inAll: "En tout",
		turns: "Tours",
		tokensRead: "Tokens lus",
		readFromCache: "dont lus depuis le cache",
		tokensWritten: "Tokens écrits",
		apiCost: "Coût équivalent API",
		apiCostNote: "Ce que ces tokens coûteraient par l'API : avec un abonnement, un repère pour comparer, pas une facture.",
		workTime: "Temps de travail",
		byDay: "Par jour",
		byConversation: "Par conversation",
		byModel: "Par modèle, compte et machine",
		backgroundAgents: "Agents en arrière-plan",
		agentCount: "Agents",
		largestContext: "Plus grand contexte",
		agentsByDay: "Agents par jour",
		agentsByModel: "Agents par modèle",
		agentsByConversation: "Agents par conversation ou session petite soeur",
		modelName: "Modèle",
		effortName: "Effort",
		defaultModel: "Modèle par défaut",
		defaultEffort: "Effort par défaut",
		earlierAgents: "Avant le suivi par conversation",
		context: "Contexte",
		heavy: "chargé",
		heavyNote: "Au-delà de {0} tokens, chaque étape relit tout : continuer dans une nouvelle conversation coûte moins et reprend plus vite.",
		heavyContext: "Cette conversation porte maintenant {0} tokens de contexte : continuer dans une nouvelle coûterait moins et reprendrait plus vite.",
		noUsage: "Rien d'enregistré sur cette période pour l'instant.",
		peakDay: "Le plus le {1} : {0} tokens lus.",
		usageFailed: "La consommation n'a pas pu être chargée : {0}.",
		hubDown: "le hub ne répond pas",
		tokenRefused: "Le hub a refusé le jeton de cet appareil : il a été révoqué ou remplacé. Demande-en un nouveau avec clairechan-hub pair.",
		offline: "Le hub est injoignable : cet appareil réessaie. Vérifie que Tailscale ou le VPN y accède.",
		removedConversation: "Conversation supprimée",
		loadFailed: "La conversation n'a pas pu être chargée ({0}) : rouvre-la dans un instant.",
		fromAgent: "Message d'un agent",
		views: "Vues",
		conversation: "Conversation",
		graph: "Graph",
		settings: "Paramètres",
		contextUsed: "{0} % utilisés",
		contextWaiting: "Connu dès qu'elle répond dans cette conversation.",
		mcpToolsLoaded: "Outils MCP",
		mcpToolsDeferred: "Outils MCP (différés)",
		customAgents: "Agents personnalisés",
		category_messages: "Messages",
		category_fixed: "Système, outils et mémoire",
		category_system_tools: "Outils système",
		category_memory_files: "Fichiers mémoire",
		category_skills: "Skills",
		category_mcp_tools: "Outils MCP",
		category_system_prompt: "Prompt système",
		category_mcp_instructions: "Consignes des serveurs MCP",
		category_custom_agents: "Agents personnalisés",
		category_autocompact_buffer: "Réserve d'autocompactage",
		category_compact_buffer: "Réserve de compactage",
		category_free_space: "Espace libre",
		category_used: "Utilisé",
		category_mcp_tools_deferred: "Outils MCP (différés)",
		category_system_tools_deferred: "Outils système (différés)",
		category_since_last_update: "Depuis la dernière mesure",
		fromSession: "De la session {0}",
		fromAnotherSession: "D'une autre session",
		fromTask: "Tâche de fond",
		fromChild: "Session sœur",
		childSessions: "Sessions sœurs",
		childSession: "Session sœur",
		childSessionTitle: "Une session sœur que Claire a lancée en arrière-plan pour une tâche : on la lit ici, on lui répond depuis le PC",
		childRunning: "en cours",
		childDone: "terminée",
		childFailed: "échouée",
		childCount: "{0} en cours",
		childHidden: "{0} de plus",
		childBrief: "Brief de Claire",
		childPrompt: "Dit à la session sœur",
		childFailedNote: "La session sœur a échoué avant la fin : son rapport peut manquer.",
	},
};

// Her name as the PC last told it, in place of Claire's in every text, empty to keep Claire's
let herName = "";
// Her face as the PC last told it: the hub's `/face.png` until the page hears from it, Claire's own icon while the hub has none
let herFace = "/face.png";

// An image of her face, which follows the face the PC sends
function faceImage(className = "") {
	const face = element("img", className);
	face.src = herFace;
	face.alt = "";
	face.dataset.herFace = "";
	return face;
}

function t(key, ...values) {
	const filled = (TEXT[LANG][key] ?? key).replace(/\{(\d)\}/g, (_, index) => values[index] ?? "");
	// French puts a space before a colon or a question mark, which must not start a line
	const text = LANG === "fr" ? filled.replace(/ (?=[:;?!»])|(?<=«) /g, " ") : filled;
	return herName ? text.replaceAll("Claire", herName) : text;
}

// Her name and face as the PC sent them: the title, every image of her face and every text follow
function applyAppearance(appearance) {
	herName = appearance?.name || "";
	herFace = appearance?.face || "/static/icon-192.png";
	document.title = herName || "Claire";
	document.getElementById("her-name").textContent = herName || "Claire";
	for (const face of document.querySelectorAll("img[data-her-face]")) face.src = herFace;
	translatePage();
}

// The texts the hub sends in English, which the page words in its own language; the old French of the stored history too
const HUB_TEXTS = {
	"Stopped.": "stopped",
	"Arrêté.": "stopped",
	"Conversation compacted.": "compacted",
	"No runner is connected.": "noRunner",
	"A picture could not be read.": "pictureUnreadable",
	"It runs a turn: move it once done.": "turnRunning",
	"The PC is off: its tools can change only while it is connected.": "pcOff",
};
const hubText = (text) => (HUB_TEXTS[text] ? t(HUB_TEXTS[text]) : text);

// The static page: `data-i18n` words an element's text, `data-i18n-<attribute>` one of its attributes
function translatePage() {
	document.documentElement.lang = LANG;
	for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
	for (const attribute of ["aria-label", "title", "placeholder", "alt"]) {
		for (const node of document.querySelectorAll(`[data-i18n-${attribute}]`)) node.setAttribute(attribute, t(node.getAttribute(`data-i18n-${attribute}`)));
	}
}

const state = {
	token: "",
	socket: null,
	retry: 0,
	failures: 0,
	conversations: new Map(),
	current: "",
	runners: [],
	picked: "",
	draft: { model: "", effort: "" },
	outdated: false,
	machines: {},
	limits: {},
	places: {},
	events: new Map(),
	loaded: new Set(),
	loading: new Map(),
	unreachable: new Map(),
	busy: new Set(),
	stick: true,
	unread: new Set(),
	answered: new Set(),
	// What is picked and typed on each card of questions not answered yet, by conversation and request
	drafts: new Map(),
	// The text of the prompt this page sent from the new conversation's page, whose echo opens the conversation it created
	pending: null,
	voice: "",
	speech: false,
	said: 0,
	attachments: [],
	queues: {},
	// The conversations whose machine stayed away past the hub's grace, their prompts still waiting for it
	late: new Set(),
	// The late conversations whose warning the user closed to keep waiting, until the machine is late again
	keptWaiting: new Set(),
	// The page that takes the place of the conversation: empty, settings or consumption
	page: "",
	// Whether each conversation's context panel was opened or closed on this device, by its own choice
	contextChoice: JSON.parse(load(CONTEXT_KEY) || "{}"),
	// What last filled each conversation's context, as the hub told it
	contexts: {},
	// Whether the list shows the child sessions that ended, those running or open being always shown
	childrenOpen: load(CHILDREN_KEY) === "1",
	// The items dropped for the PC, by the request that asks it where they lie, unique as every page is told the answers
	locating: new Map(),
	// The PC's tool matrix as the hub last had it, null before the PC ever told it
	matrix: null,
};

// A child session Claire started in the background: read only, told by the PC as it runs, then ends or fails
const CHILD_STATES = { running: "childRunning", done: "childDone", failed: "childFailed" };
const isChild = (id) => Boolean(state.conversations.get(id)?.child);

// A turn runs: one sent through the hub, or a child session still at work
function isBusy(id) {
	return state.busy.has(id) || state.conversations.get(id)?.child === "running";
}

function childState(conversation) {
	return element("span", `child-state ${conversation.child}`, t(CHILD_STATES[conversation.child] || "childDone"));
}

// A branch leaving the main line, the mark of a child session in the list and the bar
function childIcon() {
	const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	icon.setAttribute("viewBox", "0 0 24 24");
	icon.setAttribute("aria-hidden", "true");
	icon.classList.add("child-icon");
	const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
	path.setAttribute("d", "M6 3v12M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9c0 5-12 4-12 6");
	icon.append(path);
	return icon;
}

// The conversation the PC's voice talks to, which its push to talk goes to
function voiceBadge() {
	const badge = element("span", "voice", t("assistant"));
	badge.title = t("voiceBadge");
	return badge;
}

// Storage can be refused in a private window: the page still works, it only forgets
function load(key) {
	try { return localStorage.getItem(key) || ""; } catch { return ""; }
}
function save(key, value) {
	try { value ? localStorage.setItem(key, value) : localStorage.removeItem(key); } catch { /* not kept */ }
}

// What Claude Code hands the session as a prompt nobody typed: another session's message, a subagent's report, a background task's end
const FOREIGN = /^\s*<(cross-session-message|agent-message|task-notification)\b[^>]*>/;
const FOREIGN_BLOCK = /<(cross-session-message|agent-message|task-notification)\b([^>]*)>([\s\S]*?)(?:<\/\1>|$)/g;
const ENTITIES = { lt: "<", gt: ">", quot: '"', apos: "'", "#39": "'", amp: "&" };

function unescape(text) {
	return text.replace(/&(lt|gt|quot|apos|#39|amp);/g, (_, name) => ENTITIES[name]);
}

// A subagent's report comes with every line indented by the harness
function dedent(text) {
	const lines = text.replace(/\r/g, "").split("\n");
	const margins = lines.filter(line => line.trim()).map(line => line.match(/^ */)[0].length);
	const margin = margins.length ? Math.min(...margins) : 0;
	return lines.map(line => line.slice(margin)).join("\n").trim();
}

// Its title and its text without the tags, the technical attributes (the sender's address, its mode, the task's ids and files) left out
function foreignPart(tag, attributes, body) {
	if (tag === "cross-session-message") {
		const name = unescape(attributes.match(/\bfrom-name="([^"]*)"/)?.[1] || "").trim();
		return { title: name ? t("fromSession", name) : t("fromAnotherSession"), text: body.trim(), open: true };
	}
	if (tag === "agent-message") {
		return { title: t("fromAgent"), text: dedent(body.replace(/^\s*\[Subagent hand-back\][^\n]*\n/, "")), open: false };
	}
	const field = name => unescape(body.match(new RegExp(`<${name}>([\\s\\S]*?)</${name}>`))?.[1] || "").trim();
	return { title: t("fromTask"), text: [field("summary"), field("result")].filter(Boolean).join("\n\n"), open: false };
}

// One card per block, as Claude Code may join several in one prompt, the text around them going in the last card
function foreign(text) {
	const cards = [];
	let rest = "";
	let last = 0;
	for (const match of text.matchAll(FOREIGN_BLOCK)) {
		const [whole, tag, attributes, body] = match;
		rest += text.slice(last, match.index);
		last = match.index + whole.length;
		const part = foreignPart(tag, attributes, body);
		const node = element("details", "msg agent");
		node.open = part.open;
		node.append(element("summary", "", part.title));
		cards.push(part.text ? rich(node, part.text) : node);
	}
	rest = (rest + text.slice(last)).trim();
	if (rest) rich(cards.at(-1), rest);
	if (cards.length === 1) return cards[0];
	const group = element("div", "foreign");
	group.append(...cards);
	return group;
}

function element(tag, className, text) {
	const node = document.createElement(tag);
	if (className) node.className = className;
	if (text !== undefined) node.textContent = text;
	return node;
}

// Markdown with its ``` code blocks, built as elements and text nodes only: nothing the model writes becomes markup
function rich(node, text) {
	text.split("```").forEach((part, index) => {
		if (index % 2) {
			const pre = element("pre");
			pre.textContent = part.replace(/^[\w-]*\n/, "");
			pre.append(copyButton(() => pre.firstChild?.textContent || ""));
			node.append(pre);
		} else if (part.trim()) {
			markdown(node, part);
		}
	});
	return node;
}

const INLINE = /(`[^`\n]+`)|(\*\*[^\n]+?\*\*|__[^_\n]+?__)|(~~[^~\n]+?~~)|(\*[^*\s][^*\n]*?\*|\b_[^_\s][^_\n]*?_\b)|\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;

// Code, bold, strikethrough, italics and links inside a line
function inline(node, text) {
	let last = 0;
	for (const match of text.matchAll(INLINE)) {
		const [whole, code, bold, strike, italic, label, href, url] = match;
		node.append(text.slice(last, match.index));
		if (code) node.append(element("code", "", code.slice(1, -1)));
		else if (bold) node.append(inline(element("strong"), bold.slice(2, -2)));
		else if (strike) node.append(inline(element("s"), strike.slice(2, -2)));
		else if (italic) node.append(inline(element("em"), italic.slice(1, -1)));
		else node.append(link(label || url, href || url));
		last = match.index + whole.length;
	}
	node.append(text.slice(last));
	return node;
}

function link(label, href) {
	const anchor = element("a", "", label);
	anchor.href = href;
	anchor.target = "_blank";
	anchor.rel = "noopener noreferrer";
	return anchor;
}

const LIST_ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TABLE_RULE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/;

// Headings, lists (one level of nesting), quotes, tables, rules and paragraphs
function markdown(node, text) {
	const lines = text.replace(/\r/g, "").split("\n");
	let paragraph = [];
	let lists = [];
	const flush = () => {
		if (paragraph.length) node.append(inline(element("p"), paragraph.join("\n")));
		paragraph = [];
	};
	for (let index = 0; index < lines.length; index++) {
		const line = lines[index];
		const item = line.match(LIST_ITEM);
		if (item) {
			flush();
			lists = listItem(node, lists, item);
			continue;
		}
		if (lists.length && /^\s{2,}\S/.test(line)) {
			inline(lists.at(-1).lastChild, ` ${line.trim()}`);
			continue;
		}
		lists = [];
		const heading = line.match(/^(#{1,6})\s+(.*)$/);
		if (!line.trim()) flush();
		else if (heading) (flush(), node.append(inline(element(`h${Math.min(heading[1].length + 2, 6)}`), heading[2])));
		else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) (flush(), node.append(element("hr")));
		else if (/^\s*>/.test(line)) (flush(), node.append(inline(element("blockquote"), line.replace(/^\s*>\s?/, ""))));
		else if (line.includes("|") && TABLE_RULE.test(lines[index + 1] || "")) {
			flush();
			index = table(node, lines, index);
		} else paragraph.push(line);
	}
	flush();
}

// Adds a list item, nested under the previous one when indented, and returns the open lists
function listItem(node, lists, [, indent, marker, text]) {
	const tag = /\d/.test(marker) ? "ol" : "ul";
	const depth = indent.length >= 2 && lists.length ? 1 : 0;
	lists = lists.slice(0, depth + 1);
	if (!lists[depth] || lists[depth].tagName.toLowerCase() !== tag) {
		const list = element(tag);
		if (tag === "ol" && parseInt(marker, 10) > 1) list.start = parseInt(marker, 10);
		(depth ? lists[0].lastChild : node).append(list);
		lists[depth] = list;
	}
	lists[depth].append(inline(element("li"), text));
	return lists;
}

// A table of the lines from `start`, its header then its rows, and returns the index of its last line
function table(node, lines, start) {
	const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
	const grid = element("table");
	const head = element("tr");
	cells(lines[start]).forEach((cell) => head.append(inline(element("th"), cell)));
	grid.append(head);
	let index = start + 2;
	for (; index < lines.length && lines[index].includes("|"); index++) {
		const row = element("tr");
		cells(lines[index]).forEach((cell) => row.append(inline(element("td"), cell)));
		grid.append(row);
	}
	const wrapper = element("div", "table");
	wrapper.append(grid);
	node.append(wrapper);
	return index - 1;
}

// When a conversation last moved, in the zone and language of the thread's times: its hour today, else its day
function when(seconds) {
	const date = new Date(seconds * 1000);
	const timeZone = load(ZONE_KEY) || undefined;
	const day = (moment) => moment.toLocaleDateString(LOCALE, { timeZone });
	return day(date) === day(new Date())
		? date.toLocaleTimeString(LOCALE, { timeZone, hour: "2-digit", minute: "2-digit" })
		: date.toLocaleDateString(LOCALE, { timeZone, day: "numeric", month: "short" });
}

function title(conversation) {
	return conversation?.title || t("newConversation");
}

// What a tool works on, in a few words
function summary(input) {
	const value = input?.command ?? input?.file_path ?? input?.pattern ?? input?.url ?? input?.description;
	return value ? String(value) : JSON.stringify(input ?? {}).slice(0, 160);
}

const fileName = (path) => String(path || "").split(/[\\/]/).pop();

// The site of an address, or the address itself when it is relative or not one
function site(url) {
	try { return new URL(url).host || String(url); } catch { return String(url || ""); }
}

// A tool call as a sentence: the description Claude gives a command, or what the tool does and on what
function describe(tool, input = {}) {
	switch (tool) {
		case "Bash":
		case "PowerShell":
			return input.description || t("runCommand", input.command || "");
		case "Read":
			return t("read", fileName(input.file_path));
		case "Write":
			return t("write", fileName(input.file_path));
		case "Edit":
		case "MultiEdit":
		case "NotebookEdit":
			return t("edit", fileName(input.file_path || input.notebook_path));
		case "Grep":
			return t("grep", input.pattern || "");
		case "Glob":
			return t("glob", input.pattern || "");
		case "WebFetch":
			return t("webFetch", site(input.url));
		case "WebSearch":
			return t("webSearch", input.query || "");
		case "Agent":
		case "Task":
			return t("agent", input.description || "");
		case "TodoWrite":
			return t("todo");
		case "ToolSearch":
			return t("loadTools");
		default: {
			const [, server, name] = tool.match(/^mcp__(.+?)__(.+)$/) || [];
			if (server === "clairechan") return t("claireAction", name.replaceAll("_", " "));
			return server ? t("tool", server, name.replaceAll("_", " ")) : tool;
		}
	}
}

// Whether each foldable block of the thread was last left open, kept across its renders
const unfolded = new Map();

// When an event happened, in the zone picked in the settings, else the device's own, which a browser that hides it gives as UTC
function stamp(at) {
	const node = element("time", "at");
	if (!at) return node;
	const date = new Date(at * 1000);
	const zone = load(ZONE_KEY) || undefined;
	const day = (moment) => moment.toLocaleDateString(LOCALE, { timeZone: zone });
	const options = { timeZone: zone, hour: "2-digit", minute: "2-digit" };
	if (load(SECONDS_KEY) === "1") options.second = "2-digit";
	if (day(date) !== day(new Date())) Object.assign(options, { day: "numeric", month: "short" });
	node.textContent = date.toLocaleString(LOCALE, options);
	node.dateTime = date.toISOString();
	return node;
}

// Every text is written once at start, so a new language reloads the page
function languagePicker() {
	const own = element("option", "", t("deviceLanguage"));
	own.value = "";
	const languages = [["fr", "Fran\u00e7ais"], ["en", "English"]].map(([code, name]) => {
		const option = element("option", "", name);
		option.value = code;
		return option;
	});
	$("language").replaceChildren(own, ...languages);
	$("language").value = load(LANG_KEY);
	$("language").onchange = () => {
		save(LANG_KEY, $("language").value);
		location.reload();
	};
}

function zonePicker() {
	const device = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const zones = Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : [];
	const own = element("option", "", t("deviceZone", device));
	own.value = "";
	$("zone").replaceChildren(own, ...zones.map((zone) => {
		const option = element("option", "", zone);
		option.value = zone;
		return option;
	}));
	$("zone").value = load(ZONE_KEY) || "";
	$("zone").onchange = () => {
		save(ZONE_KEY, $("zone").value);
		renderList();
		renderThread();
	};
}

// What a tool call does, so that a run of calls reads as one line: its kind, and the file or tool it names
function kindOf(tool, input = {}) {
	switch (tool) {
		case "Bash":
		case "PowerShell":
			return ["commands"];
		case "Read":
			return ["read", fileName(input.file_path)];
		case "Write":
		case "Edit":
		case "MultiEdit":
		case "NotebookEdit":
			return ["edited", fileName(input.file_path || input.notebook_path)];
		case "Grep":
		case "Glob":
			return ["searched"];
		case "WebFetch":
		case "WebSearch":
			return ["web"];
		case "Agent":
		case "Task":
			return ["agents"];
		default:
			return ["used", (tool.match(/^mcp__(.+?)__/) || [])[1] || tool];
	}
}

const RECAP = {
	commands: (count) => (count > 1 ? t("ranCommands", count) : t("ranCommand")),
	read: (count, names) => (names.size > 1 ? t("readFiles", names.size) : t("readFile", [...names][0])),
	edited: (count, names) => (names.size > 1 ? t("editedFiles", names.size) : t("editedFile", [...names][0])),
	searched: (count) => (count > 1 ? t("searched", count) : t("searchedOnce")),
	web: (count) => (count > 1 ? t("web", count) : t("webOnce")),
	agents: (count) => (count > 1 ? t("ranAgents", count) : t("ranAgent")),
	used: (count, names) => (count > 1 ? t("usedTimes", [...names][0], count) : t("used", [...names][0])),
};

// A run of tool calls in one line, by kind in the order they came: "Ran 4 commands, read server.py, used clairechan 2 times"
function recap(tools) {
	const kinds = new Map();
	for (const tool of tools) {
		const [kind, name] = kindOf(tool.tool, tool.input);
		const key = kind === "used" ? `used:${name}` : kind;
		const entry = kinds.get(key) || { kind, count: 0, names: new Set() };
		entry.count += 1;
		entry.names.add(name);
		kinds.set(key, entry);
	}
	const line = [...kinds.values()].map(({ kind, count, names }) => RECAP[kind](count, names)).join(", ");
	return LANG === "en" ? `${line.charAt(0).toUpperCase()}${line.slice(1)}` : line;
}

// A run of tool calls, in one line of what it did with the pictures they returned, unfolded on a tap into each call.
// The run of a turn still going shows the call it is on
function steps(tools, results, live) {
	const group = element("details", live ? "steps live" : "steps");
	const key = `${state.current}:${tools[0].id}`;
	group.open = unfolded.get(key);
	group.ontoggle = () => unfolded.set(key, group.open);
	const outcomes = tools.map((tool) => (tool.use ? results.get(tool.use) : undefined));
	const failed = outcomes.filter((result) => result?.failed).length;
	const last = tools.at(-1);
	const head = element("summary");
	head.append(element("span", "step-text", live ? describe(last.tool, last.input) : recap(tools)));
	if (failed) head.append(element("span", "step-failed", t("failedCount", failed)));
	head.append(thumbnails(outcomes.flatMap((result) => result?.images || [])), stamp(last.at));
	group.append(head);
	const list = element("ol");
	tools.forEach((tool, index) => list.append(step(tool, outcomes[index])));
	group.append(list);
	return group;
}

function step(tool, result) {
	const item = element("li");
	const line = element("div", "step-line");
	line.append(element("span", "step-text", describe(tool.tool, tool.input)));
	if (result?.failed) line.append(element("span", "step-failed", t("toolFailed")));
	line.append(thumbnails(result?.images || []), stamp(tool.at));
	item.append(line, element("code", "", `${tool.tool} · ${summary(tool.input)}`.slice(0, 200)));
	if (result?.text) item.append(element("pre", "step-error", result.text));
	return item;
}

const THUMBNAILS = 3;
function thumbnails(names) {
	const row = element("span", "thumbs");
	row.append(...names.slice(0, THUMBNAILS).map((name) => picture(name, t("toolImage"))));
	if (names.length > THUMBNAILS) row.append(element("span", "more", `+${names.length - THUMBNAILS}`));
	return row;
}

// Connection

// The socket of a previous connection, closed without the reconnection its close would schedule
function dropSocket() {
	clearTimeout(state.retry);
	const socket = state.socket;
	state.socket = null;
	if (!socket) return;
	socket.onclose = socket.onmessage = null;
	socket.close();
}

function connect() {
	dropSocket();
	// Another tab may have renewed the token since: the stored one is the one that works
	state.token = load(TOKEN_KEY) || state.token;
	const token = state.token;
	const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/client?token=${encodeURIComponent(token)}`;
	const socket = new WebSocket(url);
	state.socket = socket;
	socket.onopen = () => {
		state.failures = 0;
		$("offline").hidden = true;
	};
	socket.onmessage = (message) => receive(JSON.parse(message.data));
	socket.onclose = (closing) => {
		if (closing.code === 4401 && load(TOKEN_KEY) === token) {
			forget(t("tokenRefused"));
			return;
		}
		const wait = RETRY_MS[Math.min(state.failures++, RETRY_MS.length - 1)];
		$("offline").hidden = state.failures < 2;
		$("offline").textContent = t("offline");
		state.retry = setTimeout(connect, wait);
	};
}

function send(message) {
	if (state.socket?.readyState === WebSocket.OPEN) {
		state.socket.send(JSON.stringify(message));
		return true;
	}
	return false;
}

// A call to the hub's API with the device's token: a refused token is forgotten, and any failure throws
async function api(path, init = {}) {
	const token = state.token;
	const response = await fetch(path, { ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } });
	if (response.status === 401 && token === state.token) forget(t("tokenRefused"));
	if (!response.ok) throw new Error((await response.json().catch(() => null))?.error || String(response.status));
	return response;
}

// A token lasts a few weeks once issued: the hub asks for a new one each day the page is used, the former one ending at once
async function renew() {
	try {
		const { token } = await (await api("/api/token", { method: "POST" })).json();
		if (!token) return;
		state.token = token;
		save(TOKEN_KEY, token);
	} catch { /* kept until the next day it is asked */ }
}

// Signing out revokes the token on the hub too, so that a copy of it left elsewhere opens nothing
async function signOut() {
	try { await api("/api/token", { method: "DELETE" }); } catch { /* forgotten here all the same */ }
	forget();
}

function receive(message) {
	switch (message.kind) {
		case "hello":
			state.conversations = new Map(message.conversations.map((conversation) => [conversation.id, conversation]));
			setRunners(message.runners);
			state.machines = message.machines || {};
			state.limits = message.limits || {};
			state.voice = message.voice || "";
			state.speech = Boolean(message.speech);
			state.queues = message.queues || {};
			state.late = new Set(message.late || []);
			state.busy = new Set(message.busy || []);
			state.matrix = message.matrix || null;
			applyAppearance(message.appearance);
			if (message.renew) renew();
			// The thread on screen stays until its history comes again, the others are fetched once opened
			state.loaded.clear();
			state.loading.clear();
			for (const id of state.events.keys()) if (id !== state.current) state.events.delete(id);
			if (state.current && !state.conversations.has(state.current)) state.current = "";
			listen();
			renderAll();
			renderTools();
			if (state.current) open(state.current);
			break;
		case "conversation": {
			const before = state.conversations.get(message.id);
			state.conversations.set(message.id, { ...before, ...message });
			if (message.child) onChild(message, before);
			renderList();
			renderBar();
			break;
		}
		case "queue":
			state.queues[message.conversation] = message.items;
			if (message.late) state.late.add(message.conversation);
			else if (state.late.delete(message.conversation)) state.keptWaiting.delete(message.conversation);
			if (message.conversation === state.current) renderThread();
			break;
		case "located":
			onLocated(message);
			break;
		case "takeover":
			if (message.conversation === state.current) notice(t("takeover", machineName(state.conversations.get(message.conversation)?.runner || ""), machineName(message.runner)));
			break;
		case "voice":
			state.voice = message.conversation || "";
			renderList();
			renderBar();
			break;
		case "deleted":
			state.conversations.delete(message.conversation);
			state.events.delete(message.conversation);
			state.loaded.delete(message.conversation);
			state.loading.delete(message.conversation);
			if (message.conversation in state.contextChoice) {
				delete state.contextChoice[message.conversation];
				save(CONTEXT_KEY, JSON.stringify(state.contextChoice));
			}
			if (state.current === message.conversation) open("");
			else renderList();
			break;
		case "matrix":
			state.matrix = message.matrix;
			renderTools();
			break;
		case "appearance":
			applyAppearance(message.appearance);
			renderAll();
			break;
		case "runners":
			setRunners(message.runners);
			renderRunners();
			renderTools();
			renderBar();
			if (!state.current) renderThread();
			break;
		case "event":
			onEvent(message);
			break;
		case "usage":
			onUsage(message);
			break;
		case "context":
			state.contexts[message.conversation] = message;
			if (message.conversation === state.current && contextOpen()) renderContext();
			break;
		case "error":
			if (!message.conversation || message.conversation === state.current) notice(hubText(message.text));
			if (message.conversation) state.busy.delete(message.conversation);
			renderThread();
			break;
	}
}

// A child's steps come as events as it works: its history is read again only when the hub rewrote it
function onChild(message, before) {
	if (message.rewritten && state.loaded.has(message.id)) {
		state.loaded.delete(message.id);
		if (message.id === state.current) loadHistory(message.id);
		else state.events.delete(message.id);
	}
	if (message.child !== "running") state.busy.delete(message.id);
	if (message.id !== state.current && before?.child === "running" && message.child !== "running") state.unread.add(message.id);
	if (message.id === state.current) renderThread();
}

function onEvent(event) {
	const id = event.conversation;
	if (event.type === "prompt" && !state.current && (event.text ?? "") === state.pending) {
		state.current = id;
		save(CURRENT_KEY, id);
		state.pending = null;
		state.loaded.add(id);
		listen();
	}
	if (event.type === "limits") {
		state.limits[event.account || ""] = event;
		renderUsage();
		return;
	}
	if (event.type === "place") {
		state.places[id] = { cwd: event.cwd || "", branch: event.branch || "", model: event.model || "", effort: event.effort || "" };
		save(PLACES_KEY, JSON.stringify(state.places));
		renderBar();
		return;
	}
	if (["prompt", "said", "tool", "asked"].includes(event.type)) state.busy.add(id);
	if (["reply", "failed", "died"].includes(event.type)) state.busy.delete(id);
	const item = { ...event, kind: event.type };
	if (state.loaded.has(id)) state.events.set(id, [...(state.events.get(id) || []), item]);
	else state.loading.get(id)?.push(item);
	if (id === state.current) {
		renderThread();
		if (event.type === "reply" && !isChild(id)) say(event);
	} else if (["reply", "asked", "failed"].includes(event.type)) {
		state.unread.add(id);
	}
	renderList();
	renderBar();
}

// Conversations

// The settings or the consumption take the place of the conversation, until one is opened or the back button pressed
function showPage(page) {
	state.page = page;
	for (const id of ["settings", "consumption"]) $(id).hidden = id !== page;
	document.querySelector(".main").hidden = Boolean(page);
	for (const button of $("views").querySelectorAll("button")) {
		if (button.dataset.view === page) button.setAttribute("aria-current", "page");
		else button.removeAttribute("aria-current");
	}
	placeContext();
	closeDrawer();
}

// Context: what fills the open conversation's context, beside it while its panel is open, asked again of its session as it opens

// Beside the conversation the panel is open until its person closes it, elsewhere it covers the conversation and waits to be opened
const ROOMY = window.matchMedia("(min-width: 1101px)");
const contextOpen = () => Boolean(state.current) && (state.contextChoice[state.current] ?? ROOMY.matches);

function placeContext() {
	const shown = contextOpen();
	$("context").hidden = !shown || Boolean(state.page);
	$("toggle-context").setAttribute("aria-pressed", String(shown));
}

// Opens or closes the open conversation's panel, which each conversation remembers on this device
function toggleContext() {
	if (!state.current) return;
	state.contextChoice[state.current] = !contextOpen();
	save(CONTEXT_KEY, JSON.stringify(state.contextChoice));
	placeContext();
	if (contextOpen()) refreshContext();
}

const CATEGORY_COLORS = {
	messages: "#5b8def", system_tools: "#e8743b", memory_files: "#3fb27f", skills: "#d9a929", mcp_tools: "#33b5c9",
	system_prompt: "#9d8cf0", mcp_instructions: "#c46fd6", custom_agents: "#e0607e", since_last_update: "#a77bff",
};
// The rows in the order of Claude's own panel, a category it does not know of going after the others it counts as used
const CATEGORY_ORDER = [
	"messages", "system_tools", "memory_files", "skills", "mcp_tools", "system_prompt", "mcp_instructions", "custom_agents",
	"since_last_update", "autocompact_buffer", "compact_buffer", "free_space", "mcp_tools_deferred", "system_tools_deferred",
];
const rank = (row) => (CATEGORY_ORDER.includes(row.id) ? CATEGORY_ORDER.indexOf(row.id) : row.kind === "used" ? 7.5 : 99);
const categoryName = (row) => TEXT[LANG][`category_${row.id}`] ?? row.name;
const percents = new Intl.NumberFormat(LOCALE, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const share = (tokens, total) => percents.format(tokens / Math.max(1, total));

function refreshContext() {
	renderContext();
	send({ kind: "context", conversation: state.current });
}

function contextRow(row, total) {
	const line = element("div", "context-row");
	const swatch = element("span", "swatch");
	swatch.style.background = CATEGORY_COLORS[row.id] || "var(--muted)";
	// A deferred row stays out of the window: a short line stands for its share
	const shown = row.kind === "deferred" ? element("span", "context-share none") : element("span", "context-share", share(row.tokens, total));
	line.append(swatch, element("span", "", categoryName(row)), element("span", "context-value", compact.format(row.tokens)), shown);
	return line;
}

// A count that unfolds into the names it counts
function contextCount(label, names) {
	const line = element("details", "context-count");
	const summary = element("summary");
	summary.append(element("span", "", label), element("span", "context-value", String(names.length)));
	line.append(summary, ...names.map((name) => element("div", "context-name", name)));
	return line;
}

// In the order of Claude's own panel and adding up to what is used: the gain since the measure before is taken out of the messages
function contextRows(known) {
	const messages = known.categories.find((row) => row.id === "messages");
	const since = Math.max(0, Math.min(known.added, messages?.tokens ?? 0));
	const rows = known.categories.map((row) => (row === messages ? { ...row, tokens: row.tokens - since } : row));
	if (since) rows.push({ id: "since_last_update", name: "Since last update", tokens: since, kind: "used" });
	return rows.sort((a, b) => rank(a) - rank(b));
}

function renderContext() {
	const body = $("context-body");
	const known = state.contexts[state.current];
	if (!known) {
		body.replaceChildren(element("div", "empty-note", t("contextWaiting")));
		return;
	}
	const rows = contextRows(known);
	const stack = element("div", "stack");
	for (const row of rows.filter((category) => category.kind === "used")) {
		const part = element("div");
		part.style.width = `${(100 * row.tokens) / Math.max(1, known.window)}%`;
		part.style.background = CATEGORY_COLORS[row.id] || "var(--muted)";
		part.title = `${categoryName(row)} ${compact.format(row.tokens)}`;
		stack.append(part);
	}
	const total = element("div", "context-total");
	total.title = known.estimated ? `${known.model} (${t("contextEstimated")})` : known.model;
	const percent = Math.round((100 * known.used) / Math.max(1, known.window));
	total.append(element("span", "", t("contextUsed", percent)), element("span", "context-value", `${compact.format(known.used)} / ${compact.format(known.window)}`));
	body.replaceChildren(
		total, stack, ...rows.map((row) => contextRow(row, known.window)),
		...[[t("mcpToolsLoaded"), known.mcp_tools], [t("customAgents"), known.agents], [t("mcpToolsDeferred"), known.mcp_deferred]]
			.filter(([, names]) => names.length).map(([label, names]) => contextCount(label, names)),
	);
}

const showSettings = (shown) => showPage(shown ? "settings" : "");

// Her tools: the PC's matrix, a switch per themed group, per group of actions or MCP server in it, and per tool.
// The PC owns it: a switch goes to the PC, which sends the whole matrix back; while the PC is away, it is read only.
const switchedOff = (path) => state.matrix.off.includes(path);

function above(path) {
	const parts = path.split("/");
	return parts.slice(0, -1).some((_, index) => switchedOff(parts.slice(0, index + 1).join("/")));
}

function toolSwitch(label, path, live) {
	const row = element("label", `toggle tool depth-${path.split("/").length}`);
	if (above(path)) row.classList.add("held");
	const box = document.createElement("input");
	box.type = "checkbox";
	box.checked = !switchedOff(path);
	box.disabled = !live;
	box.onchange = () => send({ kind: "matrix_set", path, on: box.checked, revision: state.matrix.revision });
	row.append(box, element("span", "", label));
	return row;
}

function renderTools() {
	const body = $("tools");
	const open = new Set([...body.querySelectorAll("details[open]")].map((details) => details.dataset.theme));
	body.replaceChildren();
	if (!state.matrix) {
		body.append(element("p", "muted", t("toolsUnknown")));
		return;
	}
	const live = state.runners.includes("pc");
	if (!live) body.append(element("p", "muted", t("toolsOffline", stamp(state.matrix.at).textContent)));
	for (const theme of state.matrix.themes) {
		const details = element("details", "tool-theme");
		details.dataset.theme = theme.id;
		details.open = open.has(theme.id);
		const summary = element("summary");
		summary.append(toolSwitch(theme.title, theme.id, live));
		details.append(summary);
		for (const item of theme.items) {
			const path = `${theme.id}/${item.id}`;
			details.append(toolSwitch(item.title, path, live));
			for (const tool of item.tools) details.append(toolSwitch(tool, `${path}/${tool}`, live));
		}
		body.append(details);
	}
}

// Consumption

const compact = new Intl.NumberFormat(LOCALE, { notation: "compact", maximumFractionDigits: 1 });
const dollars = new Intl.NumberFormat(LOCALE, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const read = (row) => row.input + row.cache_read + row.cache_write;

function hours(ms) {
	const minutes = Math.round(ms / 60000);
	return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}

async function showConsumption() {
	showPage("consumption");
	const days = Number($("usage-span").value);
	const body = $("consumption-body");
	try {
		renderConsumption(await (await api(`/api/usage?days=${days}`)).json());
	} catch (error) {
		body.replaceChildren(element("div", "alert", t("usageFailed", reason(error))));
	}
}

function card(heading, ...children) {
	const section = element("section", "card");
	section.append(element("h3", "", heading), ...children);
	return section;
}

function figure(label, value, note) {
	const row = element("div", "figure");
	row.append(element("span", "", label), element("strong", "", value));
	if (note) row.title = note;
	return row;
}

// A label, a track filled to `share` of its width, and the value it stands for
function gauge(className, label, share, value, high = false) {
	const line = element("div", className);
	const track = element("div", "track");
	const fill = element("div", high ? "fill high" : "fill");
	fill.style.width = `${100 * share}%`;
	track.append(fill);
	line.append(label, track, value);
	return line;
}

const dayName = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });

// A column per day of the last `span`, days without use included, the hovered one saying its tokens read
function dayChart(rows, span) {
	const used = new Map(rows.map((row) => [row.day, read(row)]));
	const noon = new Date();
	noon.setHours(12, 0, 0, 0);
	const days = Array.from({ length: span }, (_, index) => new Date(noon.getTime() - (span - 1 - index) * 86400000).toLocaleDateString("en-CA"));
	const top = Math.max(1, ...used.values());
	const columns = element("div", "day-columns");
	columns.append(...days.map((iso) => {
		const column = element("div", "day-column");
		const fill = element("div", "fill");
		fill.style.height = `${(100 * (used.get(iso) ?? 0)) / top}%`;
		column.title = `${dayName(iso)} · ${compact.format(used.get(iso) ?? 0)}`;
		column.append(fill);
		return column;
	}));
	const axis = element("div", "day-axis");
	axis.append(element("span", "", dayName(days[0])), element("span", "", dayName(days.at(-1))));
	const peak = rows.reduce((best, row) => (read(row) > read(best) ? row : best), rows[0]);
	return [columns, axis, element("p", "card-note", t("peakDay", compact.format(read(peak)), dayName(peak.day)))];
}

// The totals first, then the days, then the detail, so that the longest cards never push the totals down
function renderConsumption(data) {
	const parts = [
		data.total.turns > 0 && turnCards(data),
		data.agents.total.agents > 0 && agentCards(data.agents, data.days_shown),
	].filter(Boolean);
	$("consumption-body").replaceChildren(
		...["totals", "days", "details"].flatMap((kind) => parts.flatMap((part) => part[kind])),
		...(parts.length ? [] : [element("div", "empty-note", t("noUsage"))]),
	);
}

function turnCards(data) {
	const total = data.total;
	const heavy = (row) => row.context > data.heavy_context;
	const conversations = data.conversations.map((row) => {
		const line = element("div", `usage-row${heavy(row) ? " heavy" : ""}`);
		const name = element("button", "usage-name", row.title || t("removedConversation"));
		name.type = "button";
		if (state.conversations.has(row.id)) name.onclick = () => open(row.id);
		else name.disabled = true;
		const context = `${t("context")} ${compact.format(row.context)}${heavy(row) ? ` · ${t("heavy")}` : ""}`;
		const details = `${row.turns} ${t("turns").toLowerCase()} · ${compact.format(read(row))} ${t("tokensRead").toLowerCase()} · ${dollars.format(row.cost)}`;
		line.append(name, element("span", "usage-details", details), element("span", "usage-context", context));
		return line;
	});
	const models = data.models.map((row) => figure(
		[row.model || "?", row.account, machineName(row.runner)].filter(Boolean).join(" · "),
		`${compact.format(read(row))} · ${dollars.format(row.cost)}`,
	));
	return {
		totals: [card(t("inAll"),
			figure(t("turns"), String(total.turns)),
			figure(t("tokensRead"), compact.format(read(total))),
			figure(t("readFromCache"), `${Math.round((100 * total.cache_read) / Math.max(1, read(total)))} %`),
			figure(t("tokensWritten"), compact.format(total.output)),
			figure(t("apiCost"), dollars.format(total.cost), t("apiCostNote")),
			figure(t("workTime"), hours(total.duration_ms)),
			element("p", "card-note", t("apiCostNote")),
		), card(t("byModel"), ...models)],
		days: [card(t("byDay"), ...dayChart(data.days, data.days_shown))],
		details: [card(t("byConversation"), ...conversations, element("p", "card-note", t("heavyNote", compact.format(data.heavy_context))))],
	};
}

// A table of numbers, its first column naming the row, which scrolls sideways where the screen is narrow
function dataTable(heads, rows) {
	const line = (tag, cells) => {
		const row = element("tr");
		row.append(...cells.map((cell) => (cell instanceof Node ? cell : element(tag, "", String(cell)))));
		return row;
	};
	const head = element("thead");
	head.append(line("th", heads));
	const body = element("tbody");
	body.append(...rows.map((cells) => line("td", cells)));
	const grid = element("table", "data-table");
	grid.append(head, body);
	const wrap = element("div", "table-wrap");
	wrap.append(grid);
	return wrap;
}

function agentCards(agents, span) {
	const total = agents.total;
	const heads = [t("agentCount"), t("turns"), t("largestContext"), t("tokensRead"), t("tokensWritten")];
	const columns = (row) => [row.agents, row.turns, compact.format(row.peak_context), compact.format(read(row)), compact.format(row.output)];
	const conversations = agents.conversations.map((row) => {
		const link = element("button", "usage-name", row.title || (row.session ? row.session.slice(0, 8) : t("earlierAgents")));
		link.type = "button";
		if (row.id && state.conversations.has(row.id)) link.onclick = () => open(row.id);
		else link.disabled = true;
		const name = element("td");
		name.append(link);
		return [name, ...columns(row)];
	});
	return {
		totals: [card(t("backgroundAgents"),
			figure(t("agentCount"), String(total.agents)),
			figure(t("turns"), String(total.turns)),
			figure(t("largestContext"), compact.format(total.peak_context)),
			figure(t("tokensRead"), compact.format(read(total))),
			figure(t("readFromCache"), `${Math.round((100 * total.cache_read) / Math.max(1, read(total)))} %`),
			figure(t("tokensWritten"), compact.format(total.output)),
		)],
		days: [card(t("agentsByDay"), ...dayChart(agents.days, span))],
		details: [
			card(t("agentsByModel"), dataTable([t("modelName"), ...heads], agents.models.map((row) => [row.model || "?", ...columns(row)]))),
			card(t("agentsByConversation"), dataTable([t("conversation"), ...heads], conversations)),
		],
	};
}

const warned = new Set();
function onUsage(message) {
	if (!message.heavy || warned.has(message.conversation)) return;
	warned.add(message.conversation);
	if (message.conversation === state.current) notice(t("heavyContext", compact.format(message.context)));
}

async function open(id) {
	showSettings(false);
	state.current = id;
	state.pending = null;
	save(CURRENT_KEY, id);
	listen();
	state.unread.delete(id);
	state.stick = true;
	closeDrawer();
	renderAll();
	if (contextOpen()) refreshContext();
	if (id && !state.loaded.has(id) && !state.loading.has(id)) await loadHistory(id);
}

// A conversation's history, and the events that came while it was fetched, which a new hello or its deletion drops
async function loadHistory(id) {
	const arrived = [];
	state.loading.set(id, arrived);
	state.unreachable.delete(id);
	try {
		const events = await (await api(`/api/conversations/${encodeURIComponent(id)}/events`)).json();
		if (state.loading.get(id) !== arrived) return;
		const known = new Set(events.map((event) => event.id));
		state.events.set(id, [...events, ...arrived.filter((event) => !event.id || !known.has(event.id))]);
		state.loaded.add(id);
	} catch (error) {
		if (state.loading.get(id) !== arrived) return;
		state.unreachable.set(id, reason(error));
	}
	state.loading.delete(id);
	if (id === state.current) renderThread();
}

function prompt(text) {
	text = text.trim();
	const images = state.attachments.map(({ type, data }) => ({ type, data }));
	if (!text && !images.length) return false;
	const first = state.current ? {} : { runner: state.picked || "", ...state.draft };
	if (!send({ kind: "prompt", conversation: state.current, text, images, ...first })) {
		notice(t("noConnection"));
		return false;
	}
	if (!state.current) state.pending = text;
	if (images.length) clearAttachments();
	toBottom();
	return true;
}

// Pictures: shrunk in the page before they leave it, kept by the hub, shown in the thread through its API

const MAX_SIDE = 1600;
const pictures = new Map();

async function shrink(file) {
	const bitmap = await createImageBitmap(file);
	const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
	const canvas = document.createElement("canvas");
	canvas.width = Math.round(bitmap.width * scale);
	canvas.height = Math.round(bitmap.height * scale);
	const context = canvas.getContext("2d");
	context.fillStyle = "#fff";
	context.fillRect(0, 0, canvas.width, canvas.height);
	context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
	const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
	const data = await new Promise((resolve) => {
		const reader = new FileReader();
		reader.onload = () => resolve(String(reader.result).split(",")[1]);
		reader.readAsDataURL(blob);
	});
	return { type: "image/jpeg", data, url: URL.createObjectURL(blob) };
}

async function attach(files) {
	for (const file of files) {
		if (!file.type.startsWith("image/") || state.attachments.length >= 4) continue;
		try {
			state.attachments.push(await shrink(file));
		} catch {
			notice(t("badImage"));
		}
	}
	renderAttachments();
}

// Other files and folders: the PC, which can read them, is asked where they lie, as a browser never tells a dropped file's path;
// the server is sent the files, which the hub keeps where its sessions read them
const FILE_BYTES = 50_000_000;

function dropped(transfer) {
	const items = [...(transfer?.items || [])].filter((item) => item.kind === "file");
	const entries = items.map((item) => {
		const entry = item.webkitGetAsEntry?.();
		const file = item.getAsFile();
		return { file, name: entry?.name || file?.name || "", folder: Boolean(entry?.isDirectory) };
	});
	attach(entries.filter(({ file, folder }) => file && !folder && file.type.startsWith("image/")).map(({ file }) => file));
	const others = entries.filter(({ file, folder }) => folder || (file && !file.type.startsWith("image/")));
	if (!others.length) return;
	const machine = state.current ? state.conversations.get(state.current)?.runner || preferred() : state.picked || preferred();
	if (machine === "pc") locateOnPc(others);
	else if (machine === "server") others.forEach(upload);
	else notice(t("noFiles"));
}

function locateOnPc(entries) {
	const request = crypto.randomUUID();
	const items = entries.map(({ file, name, folder }) => ({ name, size: file?.size ?? 0, modified: file?.lastModified ?? 0, folder }));
	if (send({ kind: "locate", request, items })) state.locating.set(request, items);
	else notice(t("noConnection"));
}

function onLocated(message) {
	const items = state.locating.get(message.request);
	if (!items) return;
	state.locating.delete(message.request);
	const paths = message.paths || [];
	insertPaths(paths.filter(Boolean));
	const missing = items.filter((_item, index) => !paths[index]).map((item) => item.name);
	if (missing.length) notice(t("notLocated", missing.join(", ")));
}

async function upload({ file, name, folder }) {
	if (folder) return notice(t("noFolderUpload", name));
	if (file.size > FILE_BYTES) return notice(t("uploadFailed", name, `> ${FILE_BYTES / 1_000_000} MB`));
	try {
		const response = await api(`/api/files?name=${encodeURIComponent(name)}`, { method: "POST", body: file });
		insertPaths([(await response.json()).path]);
	} catch (error) {
		notice(t("uploadFailed", name, error.message));
	}
}

// Absolute paths put where the cursor is in the message, quoted when they hold a space
function insertPaths(paths) {
	if (!paths.length) return;
	const box = $("text");
	const text = paths.map((path) => (path.includes(" ") ? `"${path}"` : path)).join(" ");
	const start = box.selectionStart ?? box.value.length;
	const before = box.value.slice(0, start);
	const after = box.value.slice(box.selectionEnd ?? start);
	const spaced = `${before && !/\s$/.test(before) ? " " : ""}${text}${after && !/^\s/.test(after) ? " " : ""}`;
	box.value = before + spaced + after;
	box.selectionStart = box.selectionEnd = before.length + spaced.length;
	grow();
	box.focus();
}

function clearAttachments() {
	state.attachments.forEach((attachment) => URL.revokeObjectURL(attachment.url));
	state.attachments = [];
	renderAttachments();
}

function renderAttachments() {
	const box = $("attachments");
	box.hidden = !state.attachments.length;
	box.replaceChildren(...state.attachments.map((attachment, index) => {
		const item = element("div", "attachment");
		const image = element("img");
		image.src = attachment.url;
		image.alt = t("attachedImage");
		const remove = element("button", "", "\u00d7");
		remove.type = "button";
		remove.setAttribute("aria-label", t("removeImage"));
		remove.onclick = () => {
			URL.revokeObjectURL(attachment.url);
			state.attachments.splice(index, 1);
			renderAttachments();
		};
		item.append(image, remove);
		return item;
	}));
}

// A picture of the thread, fetched with the token since an <img> cannot send it, then kept for the page's life
function source(name) {
	if (!pictures.has(name)) {
		const loading = api(`/api/images/${encodeURIComponent(name)}`)
			.then((response) => response.blob())
			.then((blob) => URL.createObjectURL(blob));
		loading.catch(() => pictures.delete(name));
		pictures.set(name, loading);
	}
	return pictures.get(name);
}

function picture(name, alt = t("sentImage")) {
	const image = element("img");
	image.alt = alt;
	image.onclick = (event) => {
		event.preventDefault();
		event.stopPropagation();
		view(name);
	};
	source(name).then((url) => { image.src = url; }, () => {});
	return image;
}

// The viewer goes through every picture of the conversation, sent or returned by a tool, in the thread's order
const viewer = { names: [], index: 0 };

function view(name) {
	const events = state.events.get(state.current) || [];
	viewer.names = events.flatMap((event) => (["prompt", "result"].includes(event.kind) ? event.images || [] : []));
	viewer.index = Math.max(0, viewer.names.indexOf(name));
	if (!viewer.names.length) viewer.names = [name];
	showPicture();
	$("viewer").showModal();
}

function showPicture() {
	const name = viewer.names[viewer.index];
	const many = viewer.names.length > 1;
	$("viewer-count").textContent = `${viewer.index + 1}/${viewer.names.length}`;
	$("viewer-count").hidden = $("viewer-previous").hidden = $("viewer-next").hidden = !many;
	$("viewer-image").removeAttribute("src");
	source(name).then((url) => {
		if (viewer.names[viewer.index] === name) $("viewer-image").src = url;
	}, () => {});
}

function turnPicture(step) {
	if (viewer.names.length < 2) return;
	viewer.index = (viewer.index + step + viewer.names.length) % viewer.names.length;
	showPicture();
}

function wireViewer() {
	const dialog = $("viewer");
	dialog.onclick = () => dialog.close();
	for (const [id, step] of [["viewer-previous", -1], ["viewer-next", 1]]) {
		$(id).onclick = (event) => {
			event.stopPropagation();
			turnPicture(step);
		};
	}
	dialog.onkeydown = (event) => {
		if (event.key === "ArrowLeft") turnPicture(-1);
		if (event.key === "ArrowRight") turnPicture(1);
	};
	let start = null;
	dialog.ontouchstart = (event) => { start = event.touches.length === 1 ? event.touches[0] : null; };
	dialog.ontouchend = (event) => {
		const end = event.changedTouches[0];
		if (!start || !end) return;
		const [dx, dy] = [end.clientX - start.clientX, end.clientY - start.clientY];
		start = null;
		if (Math.abs(dx) < 50 || Math.abs(dx) < Math.abs(dy)) return;
		event.preventDefault();
		turnPicture(dx < 0 ? 1 : -1);
	};
}

function copyButton(text) {
	const button = element("button", "copy", t("copy"));
	button.type = "button";
	button.onclick = async (event) => {
		event.stopPropagation();
		try {
			await navigator.clipboard.writeText(text());
			button.textContent = t("copied");
		} catch {
			button.textContent = t("copyFailed");
		}
		setTimeout(() => { button.textContent = t("copy"); }, 1500);
	};
	return button;
}

function rename() {
	const conversation = state.conversations.get(state.current);
	const name = conversation && window.prompt(t("renamePrompt"), conversation.title || "");
	if (name?.trim()) send({ kind: "rename", conversation: conversation.id, title: name.trim() });
}

function remove() {
	const conversation = state.conversations.get(state.current);
	if (conversation && window.confirm(t("deleteConfirm", title(conversation)))) send({ kind: "delete", conversation: conversation.id });
}

// The tools that only read: anything else, which writes or runs a command, is allowed from the phone only once confirmed
const READ_ONLY = new Set(["Read", "Glob", "Grep", "LS", "NotebookRead", "WebSearch", "TodoWrite"]);
const confirmed = (event) => READ_ONLY.has(event.tool) || window.confirm(t("allowConfirm", event.tool, summary(event.input)));

function verdict(id, request, allowed, answers) {
	if (send({ kind: "verdict", conversation: id, request, allowed, answers })) {
		state.answered.add(`${id}/${request}`);
		state.drafts.delete(`${id}/${request}`);
		renderThread();
	}
}

// Rendering

function renderAll() {
	renderRunners();
	renderList();
	renderBar();
	renderThread();
	renderUsage();
}

// A machine by the name the hub's machines.toml gives it, its id otherwise
function machineName(machine) {
	return state.machines[machine] || machine;
}

// A machine's badge, of a color of its own taken from its id: WSL runs on the PC, so it takes the PC's
function machineBadge(machine) {
	const badge = element("span", "env", machineName(machine));
	const host = machine === "wsl" ? "pc" : machine;
	const hue = [...host].reduce((sum, letter) => (sum * 31 + letter.charCodeAt(0)) % 360, 7);
	badge.style.setProperty("--hue", hue);
	return badge;
}

// The machine a new conversation goes to unless the user picks another: the PC while it is connected, as the hub prefers
function preferred() {
	return ["pc", "server", ...state.runners].find((machine) => state.runners.includes(machine));
}

// The machines as radio buttons, the connected ones and the one that holds the conversation, `current` checked.
// Each group has a name of its own, as the header's and the new conversation's cards show at once.
let radioGroups = 0;
function machineRadios(current, onPick, disabled) {
	const group = element("div", "machines");
	group.setAttribute("role", "radiogroup");
	group.setAttribute("aria-label", t("machineOf"));
	const name = `machine-${++radioGroups}`;
	for (const machine of new Set([...state.runners, current])) {
		const option = element("label", "machine");
		const input = element("input");
		input.type = "radio";
		input.name = name;
		input.checked = machine === current;
		input.disabled = disabled || !state.runners.includes(machine);
		input.onchange = () => onPick(machine);
		option.append(input, machineBadge(machine));
		if (!state.runners.includes(machine)) option.title = t("disconnected");
		group.append(option);
	}
	return group;
}

// The machine of a new conversation, the PC's by default
function machinePicker() {
	if (!state.runners.length) return element("span", "info", t("noMachine"));
	return machineRadios(state.picked, pick);
}

// The connected machines, the one picked for a new conversation kept while it stays connected
function setRunners(runners) {
	state.runners = runners;
	if (!runners.includes(state.picked)) state.picked = preferred() || "";
}

function pick(machine) {
	state.picked = machine;
	renderBar();
	renderThread();
}

// The machine of a new conversation, offered first on its empty page: one card per connected machine
function machineCards() {
	const block = element("div", "launch");
	if (!state.runners.length) {
		block.append(element("div", "launch-title", t("noMachineHint")));
		return block;
	}
	block.append(element("div", "launch-title", t("whichMachine")));
	const cards = machineRadios(state.picked, pick);
	cards.classList.add("cards");
	block.append(cards);
	return block;
}

// The machine of a conversation, which moves it once it runs nothing: the new one starts a session told its history
function machineMover(conversation) {
	if (!state.runners.length && !conversation.runner) return element("span", "info", t("noMachine"));
	const current = conversation.runner || preferred();
	if (state.runners.length === 1 && state.runners[0] === current) return machineBadge(current);
	return machineRadios(current, (machine) => {
		const asked = t("moveConfirm", title(conversation), machineName(machine));
		if (!conversation.runner || window.confirm(asked)) send({ kind: "move", conversation: conversation.id, runner: machine });
		else renderBar();
	}, state.busy.has(conversation.id));
}

const MODELS = ["opus", "sonnet", "fable", "haiku"];
const EFFORTS = ["low", "medium", "high", "xhigh", "max"];

// The model and effort of a conversation: those picked, else those its last turn answered with. A pick applies to its next turn.
// Without an id, it is the next new conversation, whose first prompt takes the pick along
function modelPickers(conversation) {
	const place = state.places[conversation.id] || {};
	// Codex takes neither
	if (place.model && !place.model.startsWith("claude-")) return [element("span", "info", [place.model, place.effort].filter(Boolean).join(" · "))];
	// "claude-opus-5-5" names the model "opus", shown as "Opus 5.5"
	const [, family, version] = /^claude-([a-z]+)-(\d{1,2}(?:-\d{1,2})*)(?!\d)/.exec(place.model || "") || [];
	const named = (model) => [model[0].toUpperCase() + model.slice(1), model === family ? version.replaceAll("-", ".") : ""].join(" ").trim();
	const picker = (key, name, fallback, values, shown, label) => {
		const select = element("select", "info");
		select.ariaLabel = select.title = t(name);
		select.append(new Option(t(fallback), ""), ...values.map((value) => new Option(label(value), value)));
		select.value = values.includes(shown) ? shown : "";
		select.disabled = state.busy.has(conversation.id);
		select.onchange = () => {
			const picked = { model: conversation.model, effort: conversation.effort, [key]: select.value };
			// Back to the default, what the last turn ran with no longer says what the next one will
			if (!select.value) place[key] = "";
			if (!conversation.id) Object.assign(conversation, picked);
			else if (!send({ kind: "model", conversation: conversation.id, ...picked })) notice(t("noConnection"));
		};
		return select;
	};
	return [
		picker("model", "modelName", "defaultModel", MODELS, conversation.model || family, named),
		picker("effort", "effortName", "defaultEffort", EFFORTS, conversation.effort || place.effort, (level) => level),
	];
}

// The folder and git branch the conversation works in, as its runner told them at the end of its last turn

function renderPlace(conversation) {
	const place = conversation && (state.places[conversation.id] || { cwd: conversation.cwd, branch: "" });
	$("place").hidden = !place || !(place.cwd || place.branch);
	if ($("place").hidden) return;
	$("place").replaceChildren();
	if (place.cwd) {
		// A narrow screen wraps the folder after one of its separators rather than inside a name
		const folder = element("span", "folder");
		folder.append(...place.cwd.split(/(?<=[\\/])/).flatMap((part) => [part, document.createElement("wbr")]));
		$("place").append(folder);
	}
	if (place.branch) $("place").append(element("span", "branch", place.branch));
}

function renderRunners() {
	const machines = [...new Set(["pc", "server", ...state.runners])];
	const chips = () => machines.map((machine) => element("span", `chip${state.runners.includes(machine) ? " on" : ""}`, machineName(machine)));
	$("runners").replaceChildren(...chips());
	$("machines").replaceChildren(...chips());
}

function conversationItem(conversation) {
	const child = conversation.child ? ` child ${conversation.child}` : "";
	const item = element("button", `item${child}${conversation.id === state.current ? " current" : ""}`);
	item.type = "button";
	item.append(element("span", "label", title(conversation)));
	const meta = element("span", "meta");
	meta.append(element("span", "", when(conversation.updated)));
	if (conversation.child) {
		const status = t(CHILD_STATES[conversation.child] || "childDone");
		const dot = element("span", `child-state ${conversation.child}`);
		dot.setAttribute("aria-label", status);
		meta.append(dot);
		item.title = `${status} · ${machineName(conversation.runner || "pc")}`;
	} else {
		if (conversation.runner) meta.append(machineBadge(conversation.runner));
		if (conversation.id === state.voice) meta.append(voiceBadge());
		if (state.busy.has(conversation.id)) meta.append(element("span", "busy", t("working")));
	}
	if (state.unread.has(conversation.id)) meta.append(element("span", "unread", t("fresh")));
	item.append(meta);
	item.onclick = () => open(conversation.id);
	return item;
}

// The child sessions that stay unfolded: those running or open, those ended (even unread) only once the section is unfolded
function childShown(child, open, current) {
	return open || child.child === "running" || child.id === current;
}

// The child sessions sit under the conversations, at the foot of the drawer: those running or open always, those ended once unfolded
function childSection(children) {
	const running = children.filter((child) => child.child === "running").length;
	const shown = (child) => childShown(child, state.childrenOpen, state.current);
	const folded = children.filter((child) => !shown(child));
	const hidden = folded.length;
	const head = element("button", `section-head${state.childrenOpen ? " open" : ""}`);
	head.type = "button";
	head.title = t("childSessionTitle");
	head.setAttribute("aria-expanded", String(state.childrenOpen));
	head.append(childIcon(), element("span", "section-name", t("childSessions")));
	if (running) head.append(element("span", "busy", t("childCount", running)));
	if (hidden) head.append(element("span", "count", t("childHidden", hidden)));
	if (folded.some((child) => state.unread.has(child.id))) head.append(element("span", "unread", t("fresh")));
	head.onclick = () => {
		state.childrenOpen = !state.childrenOpen;
		save(CHILDREN_KEY, state.childrenOpen ? "1" : "");
		renderList();
	};
	return [head, ...children.filter(shown).map(conversationItem)];
}

function renderList() {
	const sorted = [...state.conversations.values()].sort((a, b) => b.updated - a.updated);
	const children = sorted.filter((conversation) => conversation.child);
	const items = sorted.filter((conversation) => !conversation.child).map(conversationItem);
	$("list").replaceChildren(...items);
	$("children").replaceChildren(...(children.length ? childSection(children) : []));
}

function renderBar() {
	const conversation = state.conversations.get(state.current);
	$("title").textContent = title(conversation);
	$("rename").hidden = $("delete").hidden = $("more").hidden = $("toggle-context").hidden = !conversation;
	placeContext();
	const child = Boolean(conversation?.child);
	const pc = Boolean(conversation) && !child && state.runners.includes("pc");
	$("listen").hidden = !pc || conversation.id === state.voice;
	$("unlisten").hidden = !pc || conversation.id !== state.voice;
	$("text").placeholder = t(child ? "writeToChild" : "writeTo");
	const runner = conversation?.runner;
	const away = Boolean(runner) && !child && !state.runners.includes(runner);
	$("away").hidden = !away;
	$("away").textContent = away ? t("awayNote", machineName(runner)) : "";
	$("where").replaceChildren();
	renderAttachments();
	if (child) {
		const tag = element("span", "info child-tag", t("childSession"));
		tag.title = t("childSessionTitle");
		tag.prepend(childIcon());
		$("where").append(tag, childState(conversation), machineBadge(runner || "pc"));
		renderPlace(conversation);
		$("stop").hidden = true;
		return;
	}
	if (!conversation) $("where").append(machinePicker());
	else $("where").append(machineMover(conversation));
	if (runner && conversation.account) $("where").append(element("span", "info account", conversation.account));
	$("where").append(...modelPickers(conversation || state.draft));
	if (conversation && conversation.id === state.voice) $("where").append(voiceBadge());
	if (conversation && state.busy.has(conversation.id)) $("where").append(element("span", "busy", t("working")));
	renderPlace(conversation);
	$("stop").hidden = !conversation || !state.busy.has(conversation.id);
}

function renderThread() {
	const thread = $("thread");
	const events = state.current ? state.events.get(state.current) || [] : [];
	if (!events.length && !isBusy(state.current)) {
		const empty = element("div", "empty");
		const face = faceImage("face");
		const waiting = state.loaded.has(state.current) ? t("noMessages") : t("loading");
		if (state.unreachable.has(state.current)) empty.append(face, element("div", "alert", t("loadFailed", state.unreachable.get(state.current))));
		else empty.append(face, element("div", "", state.current ? waiting : t("whatAbout")));
		if (!state.current) empty.append(machineCards());
		thread.replaceChildren(empty);
		return;
	}
	const nodes = [];
	const results = new Map(events.filter((event) => event.kind === "result").map((event) => [event.use, event]));
	let tools = [];
	events.forEach((event, index) => {
		if (event.kind === "tool") {
			tools.push(event);
			return;
		}
		if (event.kind === "result") return;
		if (tools.length) nodes.push(steps(tools, results, false));
		tools = [];
		const node = renderEvent(event, events[index + 1], index === events.length - 1);
		if (node && event.kind !== "asked") node.append(stamp(event.at));
		if (node) nodes.push(node);
	});
	if (tools.length) nodes.push(steps(tools, results, isBusy(state.current)));
	if (state.conversations.get(state.current)?.child === "failed") nodes.push(element("div", "alert", t("childFailedNote")));
	if (isBusy(state.current)) {
		const typing = element("div", "typing");
		typing.append(element("span"), element("span"), element("span"));
		nodes.push(typing);
	}
	nodes.push(...(state.queues[state.current] || []).map(queued));
	if (state.late.has(state.current) && !state.keptWaiting.has(state.current)) nodes.push(lateCard(state.current));
	const stick = state.stick || events.length < 3;
	const focused = document.activeElement?.dataset?.keep && document.activeElement;
	thread.replaceChildren(...nodes);
	if (focused) keepTyping(thread, focused);
	if (stick) toBottom();
}

// The field of a card of questions the user was typing into, built again by a render, takes back the focus and the caret,
// so that the phone's keyboard stays open
function keepTyping(thread, before) {
	const field = [...thread.querySelectorAll("input[data-keep]")].find((each) => each.dataset.keep === before.dataset.keep);
	if (!field || field.disabled || !field.closest(".picked")) return;
	field.focus({ preventScroll: true });
	field.setSelectionRange(before.selectionStart, before.selectionEnd);
}

function renderEvent(event, next, last) {
	switch (event.kind) {
		case "prompt": {
			if (event.origin) return written(event);
			if (FOREIGN.test(event.text || "")) return foreign(event.text);
			if (isChild(state.current)) return childPrompt(event, last);
			const node = element("div", "msg mine");
			if (event.images?.length) node.append(pictureRow(event.images));
			const text = event.text || "";
			if (event.heard) {
				const heard = element("div", "heard");
				heard.append(element("div", "version", t("heardAs")), element("div", "", event.heard));
				node.append(heard, element("div", "version corrected-as", t("correctedAs")));
			}
			node.append(rich(element("div", "fold"), text));
			if (text.length > 720 || text.split("\n").length > 12) node.append(foldButton(node, event));
			if (event.heard) node.append(heardMark(node, event));
			return node;
		}
		case "said":
			// The last text of a turn comes again as its reply, whole, where its pieces may reach the PC's hooks out of order
			return next?.kind === "reply" && next.text ? null : rich(element("div", "msg interim"), event.text);
		case "asked":
			return renderAsk(event, last);
		case "reply": {
			const text = hubText(event.text);
			const node = rich(element("div", "msg hers"), text);
			node.append(copyButton(() => text));
			return node;
		}
		case "failed":
			return element("div", "alert", t("failed", hubText(event.text)));
		case "died":
			return element("div", "alert", t("died"));
		case "moved":
			return movedNote(event);
		default:
			return null;
	}
}

// A long prompt shows its first lines until the user unfolds it
function foldButton(node, event) {
	const key = `${state.current}:prompt:${event.at}`;
	const button = element("button", "unfold");
	button.type = "button";
	const show = () => {
		node.classList.toggle("folded", !unfolded.get(key));
		button.textContent = t(unfolded.get(key) ? "showLess" : "showMore");
	};
	button.onclick = () => {
		unfolded.set(key, !unfolded.get(key));
		show();
	};
	show();
	return button;
}

// Where a conversation went, whole from its copy or with its history only, and what did not follow it
function movedNote(event) {
	const lines = [t(event.whole ? "moved" : "movedHistory", machineName(event.from || ""), machineName(event.runner || ""))];
	if (event.folder) lines.push(t("movedFolder", event.folder));
	if (event.servers?.length) lines.push(t("movedServers", event.servers.join(", ")));
	return element("div", "moved", lines.join(" "));
}

// A spoken prompt Haiku corrected: under the mouse, its mark puts what Whisper heard in place of the text,
// and a click or a tap shows both versions in the prompt until the next one
function heardMark(node, event) {
	const key = `${state.current}:heard:${event.at}`;
	const box = element("div", "heard-box");
	const button = element("button", "heard-mark", t("corrected"));
	button.type = "button";
	button.setAttribute("aria-label", `${t("corrected")}. ${t("heardAs")}: ${event.heard}`);
	// The bubble keeps at least its height and the thread scrolls by what a longer text moved the mark, so that it stays under the pointer
	const hear = (heard) => {
		const before = button.getBoundingClientRect().top;
		node.style.minHeight = heard ? `${node.offsetHeight}px` : "";
		node.classList.toggle("hearing", heard);
		$("thread").scrollTop += button.getBoundingClientRect().top - before;
	};
	const show = () => {
		node.classList.toggle("whisper", Boolean(unfolded.get(key)));
		button.setAttribute("aria-expanded", String(Boolean(unfolded.get(key))));
	};
	// A finger has no hover: only the mouse swaps the text, and not while both versions show
	button.onpointerenter = (pointer) => hear(pointer.pointerType === "mouse" && !unfolded.get(key));
	button.onpointerleave = () => hear(false);
	button.onclick = () => {
		hear(false);
		unfolded.set(key, !unfolded.get(key));
		show();
	};
	box.append(button);
	show();
	return box;
}

// A prompt the app wrote itself, such as the order to read a child session's report: neither the user's nor hers
function written(event) {
	const node = element("div", "msg written");
	const label = element("div", "from");
	label.append(faceImage(), element("span", "", t("fromChild")));
	node.append(label);
	return rich(node, event.text || "");
}

// What Claire, or the user from the PC, told a child session: a card as another session's message is, open when it is the last event
function childPrompt(event, last) {
	const first = state.events.get(state.current)?.find((item) => item.kind === "prompt") === event;
	const node = element("details", "msg agent child-prompt");
	const key = `${state.current}:told:${event.at}`;
	node.open = unfolded.get(key) ?? last;
	node.ontoggle = () => unfolded.set(key, node.open);
	node.append(element("summary", "", t(first ? "childBrief" : "childPrompt")));
	let text = event.text || "";
	if (event.images?.length) {
		node.append(pictureRow(event.images));
		// Its text also names them, as the files the session read them from
		text = text.replace(/\s*\(pictures: [^)]*\)$/, "");
	}
	return rich(node, text);
}

function pictureRow(names) {
	const row = element("div", "pictures");
	row.append(...names.map(picture));
	return row;
}

// A prompt sent while the turn runs: it waits at the bottom until the turn's next step takes it, and may still be cancelled
function queued(item) {
	const node = element("div", "msg mine queued");
	const runner = state.conversations.get(state.current)?.runner;
	const away = runner && !state.runners.includes(runner) ? t("queuedAway", machineName(runner)) : t("queuedWaiting");
	node.append(element("div", "waiting", item.held ? t("queuedHeld") : away));
	if (item.images) node.append(element("div", "waiting", item.images > 1 ? t("images", item.images) : t("oneImage")));
	if (item.text) rich(node, item.text);
	const cancel = element("button", "cancel", t("cancel"));
	cancel.type = "button";
	cancel.onclick = () => send({ kind: "unqueue", conversation: state.current, id: item.id });
	node.append(cancel);
	return node;
}

// The machine of the conversation stayed away past the hub's grace: its prompts keep waiting for it, unless the user
// cancels them or moves the conversation by hand to a machine that resumes it from its history
function lateCard(id) {
	const conversation = state.conversations.get(id);
	const card = element("div", "ask late");
	card.append(element("div", "what", t("lateTitle", machineName(conversation.runner))));
	const buttons = element("div", "buttons");
	const choice = (text, className, onClick) => {
		const button = element("button", className, text);
		button.type = "button";
		button.onclick = onClick;
		buttons.append(button);
	};
	choice(t("keepWaiting"), "yes", () => {
		state.keptWaiting.add(id);
		renderThread();
	});
	choice(t("cancelWaiting"), "no", () => {
		for (const item of state.queues[id] || []) if (!item.held) send({ kind: "unqueue", conversation: id, id: item.id });
	});
	for (const machine of state.runners.filter((machine) => machine !== conversation.runner)) {
		choice(t("moveTo", machineName(machine)), "no", () => {
			if (window.confirm(t("moveConfirm", title(conversation), machineName(machine)))) send({ kind: "move", conversation: id, runner: machine });
		});
	}
	card.append(buttons);
	return card;
}

// The built-in tools by what they do, as the hub names them in a permission request's detail
const ASKED_TOOLS = {
	"Run a command": "toolRun",
	"Run a PowerShell command": "toolPowerShell",
	"Edit a file": "toolEdit",
	"Write a file": "toolWrite",
	"Read a file": "toolRead",
	"Edit a notebook": "toolNotebook",
	"Fetch a web page": "toolFetch",
	"Search the web": "toolSearch",
	"Start an agent": "toolAgent",
};

// A call waiting for permission as the hub details it, secrets already masked: the tool, its server, its arguments,
// a long one cut with a button that shows the rest
function askDetail(detail) {
	const name = detail.server ? `${detail.tool} (MCP ${detail.server})` : ASKED_TOOLS[detail.tool] ? t(ASKED_TOOLS[detail.tool]) : detail.tool;
	const nodes = [element("div", "what", t("asks", name))];
	if (detail.subtitle) nodes.push(element("div", "subtitle", detail.subtitle));
	for (const field of detail.fields || []) {
		const row = element("div", "argument");
		const value = element(field.code ? "code" : "span", "value", field.preview);
		row.append(element("span", "label", field.label), value);
		if (field.full) {
			const more = element("button", "more", t("seeAll"));
			more.type = "button";
			more.onclick = () => {
				const open = more.textContent === t("seeAll");
				value.textContent = open ? field.full : field.preview;
				more.textContent = t(open ? "seeLess" : "seeAll");
			};
			row.append(more);
		}
		nodes.push(row);
	}
	if (detail.hidden) nodes.push(element("div", "subtitle", t("moreArguments", detail.hidden)));
	return nodes;
}

function renderAsk(event, last) {
	const id = state.current;
	const done = !last || state.answered.has(`${id}/${event.request}`);
	const card = element("div", `ask${done ? " done" : ""}`);
	if (event.detail?.questions?.length) return renderQuestions(card, event, done);
	if (event.detail) card.append(...askDetail(event.detail));
	else card.append(element("div", "what", t("asks", event.tool)), element("code", "", summary(event.input)));
	if (!done) {
		const buttons = element("div", "buttons");
		const yes = element("button", "yes", t("yes"));
		const no = element("button", "no", t("no"));
		yes.type = no.type = "button";
		yes.onclick = () => confirmed(event) && verdict(id, event.request, true);
		no.onclick = () => verdict(id, event.request, false);
		buttons.append(yes, no);
		card.append(buttons);
	}
	return card;
}

// Claude's questions, each a list in the order her bubble numbers it for the voice: its options, a field for an answer of the
// user's own, then after the last question Chat about this, which refuses them to talk them over as Claude Code's own button
// does. A touch only picks: in a question with a single answer, the choice touched, the field included, is the only one
// picked, and Chat about this unpicks every other choice of the card. Send, at the end, goes once each question has an answer
// or Chat about this is picked, the labels picked and the text typed joined by commas as Claude Code joins them. What is
// picked and typed lives in `state.drafts`, so that a render of the thread, which builds the card again, keeps it
function renderQuestions(card, event, done) {
	const id = state.current;
	const { questions } = event.detail;
	const key = `${id}/${event.request}`;
	if (!state.drafts.has(key)) state.drafts.set(key, { chatting: false, picks: questions.map(() => ({ chosen: new Set(), own: false, typed: "" })) });
	const draft = state.drafts.get(key);
	const said = (question, pick) => {
		const typed = pick.own ? pick.typed.trim() : "";
		return [...question.options.map((option) => option.label).filter((label) => pick.chosen.has(label)), ...(typed ? [typed] : [])].join(", ");
	};
	const answers = () => Object.fromEntries(questions.map((question, place) => [question.question, said(question, draft.picks[place])]).filter(([, text]) => text));
	const updates = [];
	const refresh = () => updates.forEach((update) => update());
	const send = element("button", "yes send", t("send"));
	send.type = "button";
	send.onclick = () => verdict(id, event.request, !draft.chatting, draft.chatting ? undefined : answers());
	const chat = choice(t("chatAboutIt"), "", done, () => {
		draft.chatting = !draft.chatting;
		if (draft.chatting) for (const pick of draft.picks) {
			pick.chosen.clear();
			pick.own = false;
		}
		refresh();
	});
	card.append(element("div", "what", t("asks", t("toolQuestions"))));
	questions.forEach((question, place) => card.append(questionBox(question, draft, draft.picks[place], `${key}/${place}`, done, send, refresh, updates)));
	updates.push(() => {
		chat.classList.toggle("picked", draft.chatting);
		send.disabled = !draft.chatting && Object.keys(answers()).length < questions.length;
	});
	refresh();
	chat.classList.add("talk");
	card.lastChild.append(chat);
	if (!done) card.append(send);
	return card;
}

// One question of a card: its options, then the field of the user's own answer, which a touch or a key picks. Each wears
// the mark of a form, round for a single answer and square for several, where her bubble shows a number to say. Enter in the field presses Send, and any
// other key types, the handler never cancelling it
function questionBox(question, draft, pick, keep, done, send, refresh, updates) {
	const box = element("div", `argument question ${question.multiSelect ? "several" : "single"}`);
	if (question.header) box.append(element("span", "label", question.header));
	box.append(element("div", "text", question.question));
	const options = question.options.map((option) => choice(option.label, option.description, done, () => {
		const on = !pick.chosen.has(option.label);
		if (!question.multiSelect) {
			pick.chosen.clear();
			pick.own = false;
		}
		if (on) pick.chosen.add(option.label);
		else pick.chosen.delete(option.label);
		draft.chatting = false;
		refresh();
	}));
	const field = element("input", "typed");
	field.type = "text";
	field.placeholder = "...";
	field.disabled = done;
	field.value = pick.typed;
	field.dataset.keep = keep;
	const own = () => {
		if (!question.multiSelect) pick.chosen.clear();
		pick.own = true;
		draft.chatting = false;
		refresh();
	};
	field.onfocus = field.onclick = own;
	field.oninput = () => {
		pick.typed = field.value;
		own();
	};
	field.onkeydown = (key) => {
		if (key.key === "Enter" && !send.disabled) send.click();
	};
	const typing = element("label", "option own-answer");
	typing.append(element("span", "mark"), field);
	box.append(...options, typing);
	updates.push(() => {
		question.options.forEach((option, place) => options[place].classList.toggle("picked", pick.chosen.has(option.label)));
		typing.classList.toggle("picked", pick.own);
	});
	return box;
}

// One choice of a question: its mark, then its label over its description. Chat about this hides its mark, so that its label
// still lines up with those of the answers
function choice(label, description, done, onclick) {
	const button = element("button", "option");
	const body = element("span", "body");
	body.append(element("span", "", label));
	if (description) body.append(element("small", "", description));
	button.append(element("span", "mark"), body);
	button.type = "button";
	button.disabled = done;
	button.onclick = onclick;
	return button;
}

// The windows of an account's limits, by the names Claude Code gives them; another one shows its name made readable
const WINDOWS = {
	"five_hour": "fiveHours",
	"seven_day": "week",
	"seven_day_opus": "weekOpus",
	"seven_day_sonnet": "weekSonnet",
};
function windowName(period) {
	if (WINDOWS[period]) return t(WINDOWS[period]);
	const words = period.replaceAll("_", " ");
	return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

function renderUsage() {
	const box = $("usage");
	const accounts = Object.entries(state.limits).filter(([, limits]) => limits.used);
	box.replaceChildren(...accounts.map(([name, limits]) => {
		const block = element("div");
		block.append(element("div", "account-name", name || t("account")));
		for (const [period, used] of Object.entries(limits.used)) {
			const percent = element("span", "", `${Math.round(used * 100)} %`);
			block.append(gauge("meter", element("span", "", windowName(period)), used, percent, used >= 0.9));
		}
		return block;
	}));
}

function notice(text) {
	$("thread").append(element("div", "alert", text));
	toBottom();
}

// The thread follows its end while the reader is there: after a render, a picture that loads, or the composer that shrinks
function toBottom() {
	state.stick = true;
	$("thread").scrollTop = $("thread").scrollHeight;
}

// Her voice: the hub's Japanese sound of a reply when it has a voice, else the phone's own voice reading the reply

const voice = new Audio();

// The conversation whose replies the hub readies the sound of, as soon as they come
function listen() {
	send({ kind: "speak", conversation: $("speak").checked ? state.current : "" });
}

// A phone plays a sound only after a touch has played one: a short silence played on the first touch lets later replies play
function unlockVoice() {
	const samples = 800;
	const wav = new DataView(new ArrayBuffer(44 + samples * 2));
	const text = (at, value) => [...value].forEach((letter, index) => wav.setUint8(at + index, letter.charCodeAt(0)));
	text(0, "RIFF");
	wav.setUint32(4, 36 + samples * 2, true);
	text(8, "WAVEfmt ");
	wav.setUint32(16, 16, true);
	wav.setUint16(20, 1, true);
	wav.setUint16(22, 1, true);
	wav.setUint32(24, 8000, true);
	wav.setUint32(28, 16000, true);
	wav.setUint16(32, 2, true);
	wav.setUint16(34, 16, true);
	text(36, "data");
	wav.setUint32(40, samples * 2, true);
	return play(new Blob([wav], { type: "audio/wav" }));
}

function play(sound) {
	if (voice.src) URL.revokeObjectURL(voice.src);
	voice.src = URL.createObjectURL(sound);
	return voice.play();
}

async function say(event) {
	if (!$("speak").checked) return;
	const turn = ++state.said;
	voice.pause();
	if ("speechSynthesis" in window) speechSynthesis.cancel();
	if (state.speech) {
		try {
			const url = `/api/conversations/${encodeURIComponent(event.conversation)}/events/${event.id}/voice`;
			const response = await api(url);
			if (turn !== state.said) return;
			await play(await response.blob());
			return;
		} catch {
			if (turn !== state.said) return;
		}
	}
	readAloud(event.text);
}

function readAloud(text) {
	if (!("speechSynthesis" in window)) return;
	const utterance = new SpeechSynthesisUtterance(text.replace(/```[\s\S]*?```/g, "").slice(0, 600));
	utterance.lang = LOCALE;
	speechSynthesis.speak(utterance);
}

// Drawer, composer, microphone

function closeDrawer() {
	$("drawer").classList.remove("open");
	$("scrim").classList.remove("open");
}

function grow() {
	const text = $("text");
	text.style.height = "auto";
	text.style.height = `${Math.min(text.scrollHeight, 160)}px`;
}

const recording = { recorder: null, stream: null, chunks: [], started: 0 };

async function startRecording(event) {
	event.preventDefault();
	if (recording.recorder) return;
	try {
		recording.stream = recording.stream || await navigator.mediaDevices.getUserMedia({ audio: true });
	} catch {
		notice(t("micRefused"));
		return;
	}
	recording.chunks = [];
	recording.recorder = new MediaRecorder(recording.stream);
	recording.recorder.ondataavailable = (data) => recording.chunks.push(data.data);
	recording.recorder.onstop = transcribe;
	recording.started = Date.now();
	recording.recorder.start();
	$("mic").classList.add("recording");
	navigator.vibrate?.(30);
}

function stopRecording() {
	if (!recording.recorder) return;
	recording.recorder.stop();
	$("mic").classList.remove("recording");
}

async function transcribe() {
	const recorder = recording.recorder;
	recording.recorder = null;
	if (Date.now() - recording.started < MIN_RECORDING_MS) return;
	const audio = new Blob(recording.chunks, { type: recorder.mimeType || "audio/webm" });
	$("mic").classList.add("working");
	try {
		const response = await api("/api/transcribe", { method: "POST", headers: { "Content-Type": audio.type }, body: audio });
		const heard = (await response.json()).text;
		if (heard) write(heard);
		else notice(t("heardNothing"));
	} catch {
		notice(t("transcriptionFailed"));
	} finally {
		$("mic").classList.remove("working");
	}
}

// A dictation goes where the cursor is, between spaces, to be corrected and sent by hand
function write(heard) {
	const text = $("text");
	const { selectionStart: start, selectionEnd: end, value } = text;
	const before = start && !/\s/.test(value[start - 1]) ? " " : "";
	const after = end < value.length && !/\s/.test(value[end]) ? " " : "";
	text.setRangeText(before + heard + after, start, end, "end");
	text.focus();
	grow();
}

// The token is dropped, and the pairing dialog opens, saying why when the hub refused it
function forget(why = "") {
	save(TOKEN_KEY, "");
	state.token = "";
	dropSocket();
	$("pairing-error").textContent = why;
	$("pairing-error").hidden = !why;
	if (!$("pairing").open) $("pairing").showModal();
}

// What a failed call tells the user: the hub's own answer, or that it did not answer at all
function reason(error) {
	return error instanceof TypeError ? t("hubDown") : error.message;
}

function wire() {
	translatePage();
	const thread = $("thread");
	thread.onscroll = () => (state.stick = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 80);
	thread.addEventListener("load", () => state.stick && toBottom(), true);
	new ResizeObserver(() => state.stick && toBottom()).observe(thread);
	$("stop").onclick = () => send({ kind: "stop", conversation: state.current });
	wireViewer();
	$("menu").onclick = () => {
		$("drawer").classList.add("open");
		$("scrim").classList.add("open");
	};
	$("scrim").onclick = closeDrawer;
	$("new").onclick = () => open("");
	$("rename").onclick = rename;
	$("listen").onclick = () => send({ kind: "voice", conversation: state.current });
	$("unlisten").onclick = () => send({ kind: "voice", conversation: "" });
	$("delete").onclick = remove;
	$("more").onclick = (event) => {
		event.stopPropagation();
		$("more").setAttribute("aria-expanded", String($("more-menu").classList.toggle("open")));
	};
	document.addEventListener("click", () => {
		$("more-menu").classList.remove("open");
		$("more").setAttribute("aria-expanded", "false");
	});
	$("forget").onclick = signOut;
	zonePicker();
	languagePicker();
	// A line of text holds about 1.04 characters per ch, the width of a "0"; left empty, the stylesheet's 85 stand
	const setMeasure = (characters) => document.documentElement.style.setProperty("--measure", characters ? `${characters / 1.04}ch` : "");
	$("measure").value = load(MEASURE_KEY);
	setMeasure(Number($("measure").value));
	$("measure").onchange = () => {
		save(MEASURE_KEY, $("measure").value);
		setMeasure(Number($("measure").value));
	};
	$("seconds").checked = load(SECONDS_KEY) === "1";
	$("seconds").onchange = () => {
		save(SECONDS_KEY, $("seconds").checked ? "1" : "");
		renderThread();
	};
	$("hub-address").textContent = location.host;
	$("reload").onclick = () => location.reload();
	$("open-settings").onclick = () => showSettings(true);
	$("close-settings").onclick = () => showSettings(false);
	$("open-consumption").onclick = showConsumption;
	$("close-consumption").onclick = () => showPage("");
	$("toggle-context").onclick = toggleContext;
	$("close-context").onclick = toggleContext;
	ROOMY.addEventListener("change", () => {
		placeContext();
		if (contextOpen()) refreshContext();
	});
	const views = { "": () => showPage(""), consumption: showConsumption, settings: () => showSettings(true) };
	for (const button of $("views").querySelectorAll("button")) button.onclick = views[button.dataset.view];
	for (const option of $("usage-span").options) option.textContent = t("lastDays", option.value);
	$("usage-span").onchange = showConsumption;
	$("speak").checked = load(SPEAK_KEY) === "1";
	$("speak").onchange = () => {
		save(SPEAK_KEY, $("speak").checked ? "1" : "");
		listen();
		if ($("speak").checked) unlockVoice().catch(() => {});
	};
	document.addEventListener("pointerdown", () => $("speak").checked && unlockVoice().catch(() => {}), { once: true });
	$("notify").onchange = () => ($("notify").checked ? subscribe() : unsubscribe());
	$("text").oninput = grow;
	$("text").onkeydown = (event) => {
		if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
			event.preventDefault();
			$("composer").requestSubmit();
		}
	};
	$("composer").onsubmit = (event) => {
		event.preventDefault();
		if (prompt($("text").value)) {
			$("text").value = "";
			grow();
			reloadIfIdle();
		}
	};
	$("attach").onclick = () => $("file").click();
	$("file").onchange = () => {
		attach([...$("file").files]);
		$("file").value = "";
	};
	document.addEventListener("paste", (event) => {
		const files = [...(event.clipboardData?.files || [])].filter((file) => file.type.startsWith("image/"));
		if (files.length) {
			event.preventDefault();
			attach(files);
		}
	});
	const main = document.querySelector(".main");
	main.addEventListener("dragover", (event) => {
		event.preventDefault();
		main.classList.add("dropping");
	});
	main.addEventListener("dragleave", () => main.classList.remove("dropping"));
	main.addEventListener("drop", (event) => {
		event.preventDefault();
		main.classList.remove("dropping");
		dropped(event.dataTransfer);
	});
	const mic = $("mic");
	mic.addEventListener("pointerdown", startRecording);
	for (const end of ["pointerup", "pointercancel", "pointerleave"]) mic.addEventListener(end, stopRecording);
	mic.addEventListener("contextmenu", (event) => event.preventDefault());
	$("pairing-form").onsubmit = () => {
		state.token = $("token").value.trim();
		save(TOKEN_KEY, state.token);
		connect();
	};
}

function start() {
	wire();
	// A pairing QR code opens the page with the token after the #, which never reaches the server: kept, then taken out of the address.
	// A notification opens it with its conversation there.
	const fromLink = new URLSearchParams(location.hash.slice(1)).get("token");
	const fromNotification = new URLSearchParams(location.hash.slice(1)).get("conversation");
	if (fromNotification) {
		save(CURRENT_KEY, fromNotification);
		window.history.replaceState(null, "", location.pathname);
	}
	if (fromLink) {
		save(TOKEN_KEY, fromLink);
		window.history.replaceState(null, "", location.pathname);
	}
	state.token = fromLink || load(TOKEN_KEY);
	state.current = load(CURRENT_KEY);
	state.places = JSON.parse(load(PLACES_KEY) || "{}");
	renderAll();
	if (state.token) connect();
	else $("pairing").showModal();
	watchVersion();
	showSubscription();
}

// Notifications: the browser subscribes with the hub's key, and the hub notifies it of each reply and permission request
async function showSubscription() {
	if (!("PushManager" in window) || !("serviceWorker" in navigator)) {
		$("notify").disabled = true;
		$("notify").parentElement.title = t("noNotifications");
		return;
	}
	const registration = await navigator.serviceWorker.ready;
	$("notify").checked = Boolean(await registration.pushManager.getSubscription()) && Notification.permission === "granted";
}

async function subscribe() {
	try {
		if ((await Notification.requestPermission()) !== "granted") throw new Error("refused");
		const key = await (await api("/api/push/key")).json();
		const registration = await navigator.serviceWorker.ready;
		const subscription = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key.key });
		await api("/api/push", {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify(subscription),
		});
	} catch {
		$("notify").checked = false;
		notice(t("notificationsFailed"));
	}
}

async function unsubscribe() {
	const registration = await navigator.serviceWorker.ready;
	const subscription = await registration.pushManager.getSubscription();
	if (!subscription) return;
	await api("/api/push", {
		method: "DELETE",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify({ endpoint: subscription.endpoint }),
	}).catch(() => {});
	await subscription.unsubscribe();
}

// A new version of the page takes over by itself: the hub serves a new service worker, which takes control at once,
// and the page reloads then, or once the composer is empty so that nothing typed is lost
function watchVersion() {
	if (!("serviceWorker" in navigator)) return;
	// The first service worker of a first visit takes control of a page that is already its version
	let controlled = Boolean(navigator.serviceWorker.controller);
	navigator.serviceWorker.register("/sw.js").then((registration) => {
		const check = () => registration.update().catch(() => {});
		setInterval(check, UPDATE_CHECK_MS);
		document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
	}).catch(() => {});
	navigator.serviceWorker.addEventListener("message", (event) => {
		if (event.data?.kind === "open" && event.data.conversation) open(event.data.conversation);
	});
	navigator.serviceWorker.addEventListener("controllerchange", () => {
		if (!controlled) {
			controlled = true;
			return;
		}
		state.outdated = true;
		reloadIfIdle();
	});
}

function reloadIfIdle() {
	if (state.outdated && !$("text").value.trim() && !state.attachments.length) setTimeout(() => location.reload(), 500);
}

start();
