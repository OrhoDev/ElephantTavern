import MiniSearch from 'minisearch';

export class NCELiteEngine {
    constructor() {
        this.miniSearch = new MiniSearch({
            fields: ['content', 'keywords'], // fields to index for full-text search
            storeFields: ['id', 'content', 'keywords', 'source'], // fields to return with search results
            searchOptions: {
                boost: { keywords: 2 },
                fuzzy: 0.2
            }
        });
        this.activeLore = []; // Array of { chunk, salience }
        this.decayRate = 0.65;
        this.forgetThreshold = 0.12;
    }

    /**
     * Ingest world lore JSON into the search index.
     * Expected format: array of { id, content, keywords: [string], source: string }
     */
    ingestWorldLore(loreArray) {
        if (!loreArray || !Array.isArray(loreArray)) return;
        this.miniSearch.removeAll(); // Clear existing index
        const validLore = loreArray.map((l, i) => ({
            id: l.id || `lore_${i}`,
            content: l.content || '',
            keywords: Array.isArray(l.keywords) ? l.keywords.join(' ') : (l.keywords || ''),
            source: l.source || 'world'
        }));
        this.miniSearch.addAll(validLore);
    }

    /**
     * Scan recent messages to pull relevant lore chunks into active memory.
     * @param {string} recentText - The concatenated text of the last 1-2 messages.
     */
    scanAndActivate(recentText) {
        if (!recentText || recentText.trim() === '') return;

        // Extract key terms (basic tokenizer for search)
        const searchTerms = recentText.split(/\s+/).filter(t => t.length > 3).join(' ');
        
        if (searchTerms) {
            const results = this.miniSearch.search(searchTerms);
            
            // Add top 3 results to active lore if not already present or boost their salience
            const topResults = results.slice(0, 3);
            for (const res of topResults) {
                const existing = this.activeLore.find(item => item.chunk.id === res.id);
                if (existing) {
                    existing.salience = 1.0; // Boost back to max
                } else {
                    this.activeLore.push({ chunk: res, salience: 1.0 });
                }
            }
        }
    }

    /**
     * Apply salience decay to active lore. Should be called once per turn.
     */
    applyDecay() {
        // Decay
        this.activeLore.forEach(item => {
            item.salience *= this.decayRate;
        });

        // Forget chunks below threshold
        this.activeLore = this.activeLore.filter(item => item.salience >= this.forgetThreshold);
    }

    /**
     * Group active lore into gravity tiers for prompt injection.
     * @returns { background: [], context: [], immediate: [] }
     */
    getGravityTiers() {
        const tiers = {
            background: [], // salience < 0.4
            context: [],    // salience >= 0.4 && < 0.8
            immediate: []   // salience >= 0.8
        };

        // Sort by salience descending
        const sorted = [...this.activeLore].sort((a, b) => b.salience - a.salience);

        for (const item of sorted) {
            if (item.salience >= 0.8) {
                tiers.immediate.push(item.chunk);
            } else if (item.salience >= 0.4) {
                tiers.context.push(item.chunk);
            } else {
                tiers.background.push(item.chunk);
            }
        }

        return tiers;
    }

    /**
     * Get a snapshot of currently active lore for diagnostic UI.
     */
    getActiveLoreSnapshot() {
        return this.activeLore.map(item => ({
            id: item.chunk.id,
            content: item.chunk.content,
            salience: item.salience
        }));
    }
}
