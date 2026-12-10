// SDK 0.2.2rc2 runtime plugin. No host shell/filesystem tools are exposed.
import http from 'node:http';
import { readFileSync } from 'node:fs';

export const name = 'formalwebapi-native-tools';
export const inject = ['tools'];

function invoke(socketPath, payload, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason ?? new Error('Tool call aborted'));
    const body = JSON.stringify(payload);
    const request = http.request({socketPath, path: '/call', method: 'POST',
      headers: {'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body)}}, response => {
      const chunks = [];
      let length = 0;
      response.on('data', chunk => {
        length += chunk.length;
        if (length > 2 * 1024 * 1024) request.destroy(new Error('Tool result exceeds bridge limit'));
        else chunks.push(chunk);
      });
      response.on('error', reject);
      response.on('end', () => {
        try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
        catch { reject(new Error('Invalid response from sandbox tool bridge')); }
      });
    });
    const cancel = () => request.destroy(signal.reason ?? new Error('Tool call aborted'));
    signal?.addEventListener('abort', cancel, {once: true});
    request.once('close', () => signal?.removeEventListener('abort', cancel));
    request.once('error', reject);
    request.end(body);
  });
}

export function apply(ctx, config) {
  const socketPath = process.env[config.socketPathEnv];
  if (!socketPath) throw new Error('Native sandbox bridge socket was not configured');
  const definitions = JSON.parse(readFileSync(config.schemaPath, 'utf8'));
  for (const definition of definitions) {
    ctx.tools.register({
      ...definition,
      output: {schema: {type: 'object', additionalProperties: true},
        render: (_args, value) => [{type: 'text', text: JSON.stringify(value)}]},
      // Omission keeps execution exclusive. Python also serializes dispatch.
      async execute(args, exec) {
        const value = await invoke(socketPath,
          {name: definition.name, arguments: args, call_id: exec.callId}, exec.signal);
        if (definition.name === 'submit' && value.accepted && typeof exec.concludeTurn === 'function') {
          exec.concludeTurn();
        }
        return value;
      },
    });
  }
}
