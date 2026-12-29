import { describe, expect, it } from 'vitest';
import { addItemOp } from './godInventory';

describe('addItemOp', () => {
    const items = [{ id: 'arrow', name: 'Arrow', qty: 5 }, { id: 'session-brass-compass', name: 'Brass Compass' }];

    it('adds to what is already carried', () => {
        expect(addItemOp('Ren', items, 'Arrow', '1')).toEqual({
            op: 'attribute', entity: 'Ren', key: 'inventory.arrow', value: 6,
        });
        expect(addItemOp('Ren', items, 'brass compass', '2')).toMatchObject({
            key: 'inventory.session-brass-compass', value: 3,
        });
    });

    it('starts a new item at the typed amount', () => {
        expect(addItemOp('Ren', items, 'House Key', '')).toMatchObject({ key: 'inventory.house_key', value: 1 });
        expect(addItemOp('Ren', undefined, 'Rope', '3')).toMatchObject({ key: 'inventory.rope', value: 3 });
    });
});
