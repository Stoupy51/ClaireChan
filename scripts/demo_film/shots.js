// The five acts of the demo film: each builds its stage, sets its motion from its first second, and ends as the next one starts
import { dream, cues as dreamCues } from "./acts/dream.js";
import { ending, cues as endingCues } from "./acts/ending.js";
import { jobs, cues as jobsCues } from "./acts/jobs.js";
import { opening, cues as openingCues } from "./acts/opening.js";
import { voice, cues as voiceCues } from "./acts/voice.js";

const ACTS = [opening, voice, jobs, dream, ending];
// Seconds each act lasts, 56.5 in all; the video overlaps each with the next one for TRANSITION
export const DURATIONS = [6, 11.5, 18, 10.5, 10.5];
export const TRANSITION = 0.25;
// Every sound of the film, as [second from its start, kind]
export const CUES = [openingCues, voiceCues, jobsCues, dreamCues, endingCues]
	.flatMap((cues, act) => cues.map(([second, kind]) => [DURATIONS.slice(0, act).reduce((sum, seconds) => sum + seconds, 0) + second, kind]));
const FONTS = ["40px Anton", "700 40px Unbounded", "800 40px 'Bricolage Grotesque'", "italic 40px 'Instrument Serif'", "italic 40px Fraunces", "italic 600 40px Fraunces", "40px 'Cascadia Mono'"];

export async function build(stage, shot) {
	await Promise.all(FONTS.map((font) => document.fonts.load(font)));
	return ACTS[shot - 1](stage);
}

