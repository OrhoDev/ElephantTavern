import { useEffect, useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import { useNotifications } from '../../context/NotificationContext';
import PortraitUpload from './PortraitUpload';
import RelationshipList from './RelationshipList';
import { FieldLabel } from './StudioHint';
import { buildCharacterSaveBody } from '../utils/characterPayload';
import { saveCharacterRecord } from '../utils/characterRecords';
import { nameId } from '../../utils/nameId';
import PronounsField from './PronounsField';

export default function QuickCharacterCreate({
    apiBase,
    isPersona = false,
    onSaved,
    onTalk,
    onMore,
    onRequestImport,
    onCancel,
    onDirtyChange,
}) {
    const { notify } = useNotifications();
    const [name, setName] = useState('');
    const [pronouns, setPronouns] = useState('');
    const [tagline, setTagline] = useState('');
    const [description, setDescription] = useState('');
    const [greeting, setGreeting] = useState('');
    const [portrait, setPortrait] = useState('');
    const [triples, setTriples] = useState([]);
    const [busy, setBusy] = useState(false);
    const [saved, setSaved] = useState(null);

    // The final key is only known after the first save, and the name may belong to
    // someone already: a picture chosen before that is filed under its own key.
    const [draftPortraitKey] = useState(() => `new_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`);

    const formSnap = JSON.stringify([name, pronouns, tagline, description, greeting, portrait, triples]);
    const [savedSnap, setSavedSnap] = useState(formSnap);
    const dirty = formSnap !== savedSnap;
    useEffect(() => {
        onDirtyChange?.(dirty);
    }, [dirty, onDirtyChange]);

    const save = async () => {
        const trimmed = name.trim();
        if (!trimmed || busy) return;
        setBusy(true);
        try {
            const body = buildCharacterSaveBody({
                type: isPersona ? 'persona' : 'character',
                name: trimmed,
                pronouns,
                personality: [tagline.trim(), description.trim()].filter(Boolean).join('\n\n'),
                first_message: greeting,
                portrait,
                relationship_triples: triples,
                agendas: [],
                secrets: [],
                inventory: [],
                base_techniques: [],
                state: {},
            }, { isPersona });
            const result = await saveCharacterRecord({
                apiBase,
                worldId: 'standalone',
                charKey: saved?.charId || nameId(trimmed, { word: 'character' }),
                character: body,
                create: !saved,
            });
            if (!result.ok) {
                notify(result.errorText || 'Could not save', 'error');
                return;
            }
            const info = {
                worldId: 'standalone',
                charId: saved?.charId || result.charKey,
                charName: trimmed,
                portrait,
                isPersona,
            };
            setSaved(info);
            setSavedSnap(formSnap);
            onSaved?.(info);
            notify(isPersona ? 'Persona created' : 'Character created', 'success');
        } catch (err) {
            notify(String(err?.message || err), 'error');
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="et-studio-editor">
            <div className="et-studio-editor__head">
                <h2 className="et-studio-h2">{isPersona ? 'New persona' : 'New character'}</h2>
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                <PortraitUpload
                    apiBase={apiBase}
                    worldId="standalone"
                    charId={saved?.charId || draftPortraitKey}
                    portraitUrl={portrait}
                    name={name}
                    onPortraitSaved={setPortrait}
                />
                {typeof onRequestImport === 'function' ? (
                    <GhostButton type="button" className="et-studio-btn" onClick={() => onRequestImport('standalone')}>
                        Import
                    </GhostButton>
                ) : null}
                <label className="et-studio-field">
                    <FieldLabel required>Name</FieldLabel>
                    <input
                        className="et-studio-input"
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        autoFocus
                    />
                </label>
                <PronounsField value={pronouns} onChange={setPronouns} />
                <label className="et-studio-field">
                    <FieldLabel>Greeting</FieldLabel>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={greeting}
                        placeholder={'Hello {{user}}.'}
                        onChange={(e) => setGreeting(e.target.value)}
                    />
                </label>
                <label className="et-studio-field">
                    <FieldLabel>Tagline</FieldLabel>
                    <input
                        className="et-studio-input"
                        value={tagline}
                        onChange={(e) => setTagline(e.target.value)}
                    />
                </label>
                <label className="et-studio-field">
                    <FieldLabel>Description</FieldLabel>
                    <textarea
                        className="et-studio-textarea"
                        rows={4}
                        value={description}
                        onChange={(e) => setDescription(e.target.value)}
                    />
                </label>
                <RelationshipList
                    subjectName={name}
                    triples={triples}
                    onChange={setTriples}
                    simple
                />
                <div className="et-studio-editor__head-actions">
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        disabled={!name.trim() || busy}
                        onClick={() => { void save(); }}
                    >
                        {busy ? 'Saving…' : 'Save'}
                    </PrimaryButton>
                    {saved && !isPersona ? (
                        <PrimaryButton
                            type="button"
                            className="et-studio-btn et-studio-btn--primary"
                            onClick={() => onTalk?.(saved)}
                        >
                            Talk
                        </PrimaryButton>
                    ) : null}
                    {saved ? (
                        <GhostButton type="button" className="et-studio-btn" onClick={() => onMore?.(saved)}>
                            More
                        </GhostButton>
                    ) : (
                        <GhostButton type="button" className="et-studio-btn" onClick={onCancel}>
                            Cancel
                        </GhostButton>
                    )}
                </div>
            </div>
        </div>
    );
}
