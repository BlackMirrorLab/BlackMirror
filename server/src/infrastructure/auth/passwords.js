const encoder = new TextEncoder();
const ITERATIONS = 100_000;
const KEY_LENGTH = 256;

const encodeBase64 = (bytes) => btoa(String.fromCharCode(...bytes));
const decodeBase64 = (value) => Uint8Array.from(atob(value), (char) => char.charCodeAt(0));

const derivePasswordBits = async (password, salt, iterations) => {
    const key = await crypto.subtle.importKey(
        'raw',
        encoder.encode(password),
        'PBKDF2',
        false,
        ['deriveBits']
    );

    return new Uint8Array(await crypto.subtle.deriveBits(
        { name: 'PBKDF2', salt, iterations, hash: 'SHA-256' },
        key,
        KEY_LENGTH
    ));
};

export const hashPassword = async (password) => {
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const hash = await derivePasswordBits(password, salt, ITERATIONS);
    return `pbkdf2-sha256$${ITERATIONS}$${encodeBase64(salt)}$${encodeBase64(hash)}`;
};

export const constantTimePasswordEquals = (left, right) => {
    if (typeof left !== 'string' || typeof right !== 'string') return false;
    const leftBytes = encoder.encode(left);
    const rightBytes = encoder.encode(right);
    let difference = leftBytes.length ^ rightBytes.length;
    for (let index = 0; index < 4096; index += 1) {
        difference |= (leftBytes[index] ?? 0) ^ (rightBytes[index] ?? 0);
    }
    return difference === 0;
};

export const verifyPassword = async (password, encoded) => {
    if (typeof encoded !== 'string') return false;

    const [algorithm, iterationsText, saltText, hashText] = encoded.split('$');
    const iterations = Number(iterationsText);
    if (
        algorithm !== 'pbkdf2-sha256' ||
        !Number.isInteger(iterations) ||
        iterations < 100_000 ||
        iterations > 1_000_000 ||
        !saltText ||
        !hashText
    ) return false;

    try {
        const expected = decodeBase64(hashText);
        const actual = await derivePasswordBits(password, decodeBase64(saltText), iterations);
        if (actual.length !== expected.length) return false;

        let difference = 0;
        for (let i = 0; i < actual.length; i += 1) {
            difference |= actual[i] ^ expected[i];
        }
        return difference === 0;
    } catch {
        return false;
    }
};
