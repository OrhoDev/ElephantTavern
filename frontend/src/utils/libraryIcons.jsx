/** Curated Phosphor icons for library entity craft UI + HUD fallbacks. */

import {
    Barbell,
    Boot,
    Drop,
    Eye,
    Fire,
    FirstAid,
    Flask,
    Ghost,
    Heart,
    Lightning,
    MagicWand,
    Moon,
    Package,
    Shield,
    Skull,
    Sparkle,
    Sword,
    Target,
    Tree,
    Warning,
} from '@phosphor-icons/react';

export const LIBRARY_ICON_ENTRIES = [
    { id: 'Sword', label: 'Sword', Icon: Sword },
    { id: 'Shield', label: 'Shield', Icon: Shield },
    { id: 'Flask', label: 'Flask', Icon: Flask },
    { id: 'Fire', label: 'Fire', Icon: Fire },
    { id: 'Lightning', label: 'Lightning', Icon: Lightning },
    { id: 'Heart', label: 'Heart', Icon: Heart },
    { id: 'FirstAid', label: 'Aid', Icon: FirstAid },
    { id: 'Boot', label: 'Boot', Icon: Boot },
    { id: 'Eye', label: 'Eye', Icon: Eye },
    { id: 'Skull', label: 'Skull', Icon: Skull },
    { id: 'Ghost', label: 'Ghost', Icon: Ghost },
    { id: 'MagicWand', label: 'Wand', Icon: MagicWand },
    { id: 'Sparkle', label: 'Sparkle', Icon: Sparkle },
    { id: 'Moon', label: 'Moon', Icon: Moon },
    { id: 'Drop', label: 'Drop', Icon: Drop },
    { id: 'Package', label: 'Pack', Icon: Package },
    { id: 'Target', label: 'Target', Icon: Target },
    { id: 'Warning', label: 'Warn', Icon: Warning },
    { id: 'Barbell', label: 'Power', Icon: Barbell },
    { id: 'Tree', label: 'Nature', Icon: Tree },
];

const BY_ID = Object.fromEntries(LIBRARY_ICON_ENTRIES.map((e) => [e.id, e]));

export function getLibraryIconEntry(iconName) {
    const id = String(iconName || '').trim();
    return BY_ID[id] || null;
}

export function LibraryGlyph({ iconName, size = 22, weight = 'duotone', className = '' }) {
    const entry = getLibraryIconEntry(iconName);
    if (!entry) return null;
    const Icon = entry.Icon;
    return <Icon size={size} weight={weight} className={className} aria-hidden />;
}
