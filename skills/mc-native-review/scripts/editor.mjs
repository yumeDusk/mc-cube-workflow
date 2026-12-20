import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {mkdtemp, realpath, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {basename, dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {setTimeout as delay} from 'node:timers/promises';

function connect(child) {
    let serial = 0;
    let buffer = '';
    const requests = new Map();
    function abort(error) {
        for (const task of requests.values()) task.reject(error);
        requests.clear();
    }
    const [, , , input, output] = child.stdio;
    child.on('error', abort);
    child.on('exit', () => abort(new Error('Blockbench exited')));
    input.on('error', abort);
    output.on('error', abort);
    output.setEncoding('utf8').on('data', chunk => {
        buffer += chunk;
        let end;
        while ((end = buffer.indexOf('\0')) !== -1) {
            const packet = JSON.parse(buffer.slice(0, end));
            buffer = buffer.slice(end + 1);
            const task = requests.get(packet.id);
            if (!task) continue;
            requests.delete(packet.id);
            if (packet.error) task.reject(new Error(packet.error.message));
            else task.resolve(packet.result);
        }
    });
    return async (method, params = {}, sessionId, timeout = 30000) => {
        if (child.exitCode !== null || input.destroyed) throw new Error('Editor unavailable');
        const id = ++serial;
        let timer;
        try {
            return await new Promise((resolve, reject) => {
                requests.set(id, {resolve, reject});
                timer = setTimeout(() => reject(new Error('Editor timeout: ' + method)), timeout);
                input.write(JSON.stringify({method, params, sessionId, id}) + '\0');
            });
        } finally {
            clearTimeout(timer);
            requests.delete(id);
        }
    };
}

async function attach(send, executable) {
    const page = join(dirname(executable), 'resources', 'app.asar', 'index.html');
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
        const {targetInfos} = await send('Target.getTargets');
        const target = targetInfos.find(t => t.type === 'page' && t.url.startsWith('file:///') &&
            resolve(fileURLToPath(t.url)).toLowerCase() === page.toLowerCase());
        if (target) {
            const {sessionId} = await send('Target.attachToTarget', {targetId: target.targetId, flatten: true});
            const run = async (fn, ...args) => {
                const encoded = JSON.stringify(JSON.stringify(args));
                const expression = '(' + fn.toString() + ')(...JSON.parse(' + encoded + '))';
                const response = await send('Runtime.evaluate', {
                    expression, returnByValue: true, awaitPromise: true
                }, sessionId, 90000);
                if (response.exceptionDetails) {
                    const detail = response.exceptionDetails;
                    throw new Error(detail.exception?.description ?? detail.text);
                }
                return response.result.value;
            };
            while (Date.now() < deadline) {
                if (await run(() => document.readyState === 'complete' && !!globalThis.Codecs?.project &&
                    !!globalThis.Preview?.selected && !!globalThis.Blockbench)) return run;
                await delay(150);
            }
        }
        await delay(150);
    }
    throw new Error('Expected the Blockbench desktop editor in a new instance');
}

export async function withEditor(path, action) {
    const executable = await realpath(path);
    if (process.platform !== 'win32' || basename(executable).toLowerCase() !== 'blockbench.exe') {
        throw new Error('Select a trusted Windows Blockbench.exe');
    }
    const temp = await realpath(tmpdir());
    const profile = await mkdtemp(join(temp, 'mc-cube-'));
    const child = spawn(executable, ['--user-data-dir=' + profile, '--remote-debugging-pipe', '--no-first-run'],
        {windowsHide: true, stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
    const send = connect(child);
    const closed = once(child, 'close').catch(() => {});
    try {
        const run = await attach(send, executable);
        return await action(run);
    } finally {
        if (child.pid && child.exitCode === null) {
            await send('Browser.close', {}, undefined, 2000).catch(() => {});
            const timer = setTimeout(() => child.kill(), 5000);
            await closed;
            clearTimeout(timer);
        }
        if (dirname(profile) === temp && basename(profile).startsWith('mc-cube-') &&
            await realpath(profile) === profile) {
            await rm(profile, {recursive: true, maxRetries: 6, retryDelay: 200});
        }
    }
}
