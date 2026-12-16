import test from 'node:test';
import assert from 'node:assert/strict';
import { ContentUseCases } from './ContentUseCases.js';

class ContentRepositoryStub {
    async findByType() {
        return [{ slug: 'one', title: 'One', poster: 'poster.jpg', totalEpisodes: 8 }];
    }

    async countByType(_type, search) {
        return search ? 2 : 125;
    }
}

test('catalog response includes total category count and matching search count', async () => {
    const useCases = new ContentUseCases(new ContentRepositoryStub());
    const page = await useCases.getContentListByType('series', 50, 0, 'dragon');

    assert.equal(page.total, 125);
    assert.equal(page.matching, 2);
    assert.deepEqual(page.items, [{
        slug: 'one',
        titulo: 'One',
        portada: 'poster.jpg',
        capitulos_total: 8,
    }]);
});

test('catalog without search reuses total as matching count', async () => {
    const repository = new ContentRepositoryStub();
    let countCalls = 0;
    const countByType = repository.countByType.bind(repository);
    repository.countByType = async (...args) => {
        countCalls += 1;
        return countByType(...args);
    };
    const page = await new ContentUseCases(repository).getContentListByType('movie');

    assert.equal(page.total, 125);
    assert.equal(page.matching, 125);
    assert.equal(countCalls, 1);
});
