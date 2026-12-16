import test from 'node:test';
import assert from 'node:assert/strict';
import { TursoContentRepository } from './TursoContentRepository.js';

class CaptureDatabase {
    calls = [];
    result = { rows: [] };

    async execute(query) {
        this.calls.push(query);
        return this.result;
    }
}

test('catalog count maps application types and supports server-side search', async () => {
    const db = new CaptureDatabase();
    const repository = new TursoContentRepository(db);
    db.result = { rows: [[123]] };

    assert.equal(await repository.countByType('movie'), 123);
    assert.equal(db.calls[0].args[0], 'Pelicula');
    assert.equal(db.calls[0].args[1], 0);

    db.result = { rows: [[7]] };
    assert.equal(await repository.countByType('adult_anime', 'dragon'), 7);
    assert.deepEqual(db.calls[1].args, ['adult_anime', 1, 'dragon']);
    assert.match(db.calls[1].sql, /instr\(lower\(title\), lower\(\?\)\)/);
});

test('application movie and series types query the Poseidon Turso labels', async () => {
    const db = new CaptureDatabase();
    const repository = new TursoContentRepository(db);

    await repository.findByType('movie');
    await repository.findByType('series');
    await repository.findByType('anime');
    await repository.findBySlugAndType('poseidon-series-77', 'series');

    assert.equal(db.calls[0].args[0], 'Pelicula');
    assert.equal(db.calls[1].args[0], 'Serie');
    assert.equal(db.calls[2].args[0], 'anime');
    assert.deepEqual(db.calls[3].args, ['poseidon-series-77', 'Serie']);
});
