'use strict';

/**
 * Gemini-powered streaming coach for Cutupe AI.
 *
 * Given a snapshot of the broadcast (OBS encoder health, YouTube live stats and
 * recent chat) this module asks Google Gemini to write short chat comments and
 * detailed, actionable guidance. It talks to the Generative Language REST API
 * over `fetch`; the key comes from the config or the GEMINI_API_KEY env var.
 */

const API_ROOT = 'https://generativelanguage.googleapis.com/v1beta/models';

const SYSTEM_PROMPT =
  'You are Cutupe AI, a live broadcast coach for a YouTube streamer. ' +
  'You receive a snapshot of the stream: OBS encoder health, audience stats ' +
  'and recent chat messages. ' +
  'Reply with ONLY a compact JSON object, with no markdown fences, shaped as:\n' +
  '{"comments": ["short chat messages, max 120 chars each"], ' +
  '"guidance": ["detailed, actionable observations on how the stream is going"]}\n' +
  'comments: 0-3 short messages addressed to the live chat (only when it helps). ' +
  'guidance: 2-6 detailed bullet points for the streamer covering technical ' +
  'health, audience engagement and concrete next actions. Keep a calm, ' +
  'professional tone and never invent data that is not in the snapshot.';

class AIError extends Error {}

function extractJson(text) {
  text = (text || '').trim();
  if (text.startsWith('```')) {
    const parts = text.split('```');
    text = parts.length >= 3 ? parts[1] : text.replace(/`/g, '');
    if (text.trim().toLowerCase().startsWith('json')) text = text.trim().slice(4);
  }
  text = text.replace(/`/g, '').trim();
  try {
    return JSON.parse(text);
  } catch (_e) {
    const start = text.indexOf('{');
    const end = text.lastIndexOf('}');
    if (start !== -1 && end > start) {
      return JSON.parse(text.slice(start, end + 1));
    }
    throw _e;
  }
}

class AICoach {
  constructor(apiKey, model = 'gemini-3.8-flash') {
    this.apiKey = (apiKey || '').trim();
    this.model = (model || 'gemini-3.8-flash').trim();
  }

  // -- prompt building -------------------------------------------------------
  _buildPrompt(obsStatus, video, chatLines, report) {
    const lines = [];
    if (report) {
      lines.push(
        'TASK: Write a detailed end-of-stream report on how the broadcast ' +
        'went overall, then up to 2 short thank-you remarks for the chat.'
      );
    } else {
      lines.push('TASK: Give live guidance on how the stream is going right now.');
    }

    lines.push('\nOBS / ENCODER HEALTH:');
    if (obsStatus) {
      for (const key of [
        'streaming', 'recording', 'bitrate_kbps', 'dropped_pct', 'fps',
        'cpu', 'memory_mb', 'congestion', 'duration_sec',
      ]) {
        if (obsStatus[key] !== undefined && obsStatus[key] !== null) {
          lines.push(`  - ${key}: ${obsStatus[key]}`);
        }
      }
    } else {
      lines.push('  - (no OBS data available)');
    }

    lines.push('\nYOUTUBE / AUDIENCE:');
    if (video) {
      for (const key of ['title', 'live', 'viewers', 'views', 'likes']) {
        if (video[key] !== undefined && video[key] !== null) {
          lines.push(`  - ${key}: ${video[key]}`);
        }
      }
    } else {
      lines.push('  - (no video data available)');
    }

    lines.push('\nRECENT CHAT:');
    if (chatLines && chatLines.length) {
      for (const entry of chatLines.slice(-25)) lines.push(`  - ${entry}`);
    } else {
      lines.push('  - (no recent chat)');
    }

    return lines.join('\n');
  }

  // -- API call --------------------------------------------------------------
  async analyze(obsStatus = null, video = null, chatLines = null, report = false) {
    if (!this.apiKey) {
      throw new AIError(
        'Missing Gemini API key. Add it in the AI Coach tab or set GEMINI_API_KEY.'
      );
    }

    const prompt = this._buildPrompt(obsStatus, video, chatLines, report);
    const url = `${API_ROOT}/${this.model}:generateContent?key=${this.apiKey}`;
    const body = {
      contents: [{ role: 'user', parts: [{ text: SYSTEM_PROMPT + '\n\n' + prompt }] }],
      generationConfig: { temperature: 0.5, responseMimeType: 'application/json' },
    };

    let res;
    try {
      res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
    } catch (exc) {
      throw new AIError(`Gemini network error: ${exc.message}`);
    }
    if (!res.ok) {
      const detail = await res.text().catch(() => '');
      throw new AIError(`Gemini HTTP ${res.status}: ${detail.slice(0, 300)}`);
    }

    const payload = await res.json();
    let text;
    try {
      text = payload.candidates[0].content.parts[0].text;
    } catch (_e) {
      throw new AIError(`Unexpected Gemini response: ${JSON.stringify(payload).slice(0, 300)}`);
    }

    const parsed = extractJson(text);
    const comments = (parsed.comments || []).map((c) => String(c).trim()).filter(Boolean);
    const guidance = (parsed.guidance || []).map((g) => String(g).trim()).filter(Boolean);
    return { comments, guidance };
  }
}

module.exports = { AICoach, AIError };
