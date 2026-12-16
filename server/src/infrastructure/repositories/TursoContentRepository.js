import { ContentItem, ContentDetail } from '../../domain/entities/Content.js';

const DATABASE_CONTENT_TYPES = {
    movie: 'Pelicula',
    series: 'Serie',
};

const toDatabaseContentType = (contentType) => DATABASE_CONTENT_TYPES[contentType] || contentType;

export class TursoContentRepository {
    constructor(dbClient) {
        this.db = dbClient;
    }

    async countByType(contentType, search = '') {
        const hasSearch = search.length > 0;
        const result = await this.db.execute({
            sql: `SELECT COUNT(*) as total
                  FROM content
                  WHERE content_type = ?
                    AND (? = 0 OR instr(lower(title), lower(?)) > 0)`,
            args: [toDatabaseContentType(contentType), hasSearch ? 1 : 0, search]
        });
        const row = result.rows[0];
        return Number(row?.total ?? row?.[0] ?? 0);
    }

    async findByType(contentType, limit = 50, offset = 0, search = '') {
        const hasSearch = search.length > 0;
        const result = await this.db.execute({
            sql: `SELECT slug, title as titulo, poster as portada, total_episodes as capitulos_total
                  FROM content
                  WHERE content_type = ?
                    AND (? = 0 OR instr(lower(title), lower(?)) > 0)
                  ORDER BY title ASC
                  LIMIT ? OFFSET ?`,
            args: [toDatabaseContentType(contentType), hasSearch ? 1 : 0, search, limit, offset]
        });

        return result.rows.map(row => new ContentItem(
            row.slug,
            contentType,
            row.titulo,
            row.portada,
            row.capitulos_total
        ));
    }

    async findBySlugAndType(slug, contentType) {
        const rs = await this.db.execute({
            sql: 'SELECT title, poster, total_episodes, details FROM content WHERE slug = ? AND content_type = ?',
            args: [slug, toDatabaseContentType(contentType)]
        });

        if (rs.rows.length === 0) return null;

        const row = rs.rows[0];
        const details = typeof row.details === 'string' ? JSON.parse(row.details) : row.details;
        return new ContentDetail(
            slug,
            contentType,
            row.title,
            row.poster,
            row.total_episodes,
            details
        );
    }
}
