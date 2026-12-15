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
