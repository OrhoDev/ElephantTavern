import { API_BASE } from './apiBase';
import { spokenSegments } from './spokenReply';

const spokenTurns = new Set();
let current = null;
const listeners = new Set();

function emit() {
    const key = current?.key || '';
    listeners.forEach((fn) => {
        try { fn(key); } catch { /* a listener must not stall the player */ }
    });
}

export function speakingKey() {
    return current?.key || '';
}

export function subscribeSpeaking(fn) {
    listeners.add(fn);
    fn(speakingKey());
    return () => listeners.delete(fn);
}

export function stopSpeaking() {
    const playing = current;
    current = null;
    if (!playing) {
        emit();
        return;
    }
    playing.gen += 1;
    try { playing.controller?.abort(); } catch { /* already aborted */ }
    try { playing.stopClip?.(); } catch { /* clip already finished */ }
    try { playing.audio?.pause(); } catch { /* element already gone */ }
    emit();
}

export async function loadTtsSettings() {
    const base = String(API_BASE || '').replace(/\/$/, '');
    const res = await fetch(`${base}/api/tts/settings`);
    if (!res.ok) return null;
    return res.json();
}

function playClip(blob, session) {
    return new Promise((resolve, reject) => {
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        session.audio = audio;
        session.url = url;
        let settled = false;
        const finish = () => {
            if (settled) return;
            settled = true;
            URL.revokeObjectURL(url);
            if (session.audio === audio) session.audio = null;
            if (session.url === url) session.url = '';
            session.stopClip = null;
            resolve();
        };
        session.stopClip = finish;
        audio.onended = finish;
        audio.onerror = () => {
            if (settled) return;
            settled = true;
            URL.revokeObjectURL(url);
            reject(new Error('Speech playback failed'));
        };
        audio.play().catch((err) => {
            if (settled) return;
            settled = true;
            URL.revokeObjectURL(url);
            reject(err);
        });
    });
}

async function fetchSpeech(payload, signal) {
    const base = String(API_BASE || '').replace(/\/$/, '');
    const res = await fetch(`${base}/api/tts/speak`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
    });
    if (!res.ok) {
        let detail = `Speech failed (${res.status})`;
        try {
            const data = await res.json();
            if (data?.detail) detail = String(data.detail);
        } catch {
            /* audio errors may not be JSON */
        }
        throw new Error(detail);
    }
    return res.blob();
}

/** Speak one reply. The same key stops the player instead of starting another. */
export async function speakTurn(blocks, key) {
    const id = String(key || '');
    if (!id) return;
    if (current && current.key === id) {
        stopSpeaking();
        return;
    }
    stopSpeaking();
    const controller = new AbortController();
    const session = {
        key: id,
        controller,
        audio: null,
        url: '',
        gen: 0,
        stopClip: null,
    };
    current = session;
    emit();
    const gen = session.gen;
    try {
        const settings = await loadTtsSettings();
        if (current !== session || session.gen !== gen) return;
        const segments = spokenSegments(blocks, {
            spans: settings?.spans || 'both',
            narratorVoice: settings?.narrator_voice || '',
            characterVoice: settings?.character_voice || '',
            characterVoices: settings?.character_voices || {},
        });
        if (!segments.length) return;
        const provider = settings?.provider || 'system';
        if (provider === 'system') {
            const blob = await fetchSpeech({
                segments: segments.map((segment) => ({
                    text: segment.text,
                    voice: segment.voice || '',
                })),
                verbatim: true,
            }, controller.signal);
            if (current !== session || session.gen !== gen) return;
            await playClip(blob, session);
            return;
        }
        let pending = fetchSpeech({
            text: segments[0].text,
            voice: segments[0].voice || '',
            verbatim: true,
        }, controller.signal);
        for (let i = 0; i < segments.length; i += 1) {
            if (current !== session || session.gen !== gen) return;
            const blob = await pending;
            const upcoming = segments[i + 1];
            pending = upcoming
                ? fetchSpeech({
                    text: upcoming.text,
                    voice: upcoming.voice || '',
                    verbatim: true,
                }, controller.signal)
                : null;
            if (current !== session || session.gen !== gen) return;
            await playClip(blob, session);
        }
    } catch (err) {
        if (err?.name === 'AbortError') return;
        throw err;
    } finally {
        if (current === session) {
            current = null;
            emit();
        }
    }
}

export async function maybeAutoSpeak(turnKey, blocks) {
    const key = String(turnKey || '');
    if (!key || spokenTurns.has(key)) return;
    const settings = await loadTtsSettings();
    if (!settings?.auto_read) return;
    spokenTurns.add(key);
    await speakTurn(blocks, key);
}
