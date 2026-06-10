import GroundedText from '../GroundedText';
import CharacterHoverTip, { findCharacterByName } from '../CharacterHoverTip';
import { isBlockedPortraitUrl } from '../../utils/portraitUrl';

export default function PortraitUnit({ data, portrait, side, compact, characters = [] }) {
    const init = (data.speaker || '?').split(' ').map(w => w[0]).join('').slice(0, 2).toUpperCase();
    const isThought = data.type === 'thought';
    const speakerCh = findCharacterByName(characters, data.speaker);

    const portraitSrc = portrait && !isBlockedPortraitUrl(portrait) ? portrait : null;
    const head = (
        <div className="portrait-head">
            {portraitSrc ? (
                <img src={portraitSrc} alt={data.speaker} onError={(e) => (e.target.style.display = 'none')} />
            ) : (
                <span className="portrait-init">{init}</span>
            )}
        </div>
    );

    return (
        <div className={`portrait-unit portrait-unit-${side} ${compact ? 'compact' : ''} apo`}>
            <div
                className={`portrait-bubble ${data.shout ? 'shout' : ''}`}
                style={isThought ? { borderStyle: 'dashed', borderRadius: '1.2rem' } : {}}
            >
                {isThought ? (
                    <span
                        className="tl"
                        style={{
                            fontSize: '.5rem',
                            letterSpacing: '.2em',
                            textTransform: 'uppercase',
                            opacity: 0.4,
                            display: 'block',
                            marginBottom: '.3rem',
                        }}
                    >
                        Thought
                    </span>
                ) : speakerCh ? (
                    <CharacterHoverTip character={speakerCh} rootClassName="portrait-spk-tip">
                        <span className="spk">{data.speaker}</span>
                    </CharacterHoverTip>
                ) : (
                    <span className="spk">{data.speaker}</span>
                )}
                <p style={isThought ? { fontStyle: 'italic', fontSize: 'clamp(.85rem, 1.25vw, 1rem)' } : {}}>
                    <GroundedText text={data.text} characters={characters} as="span" />
                </p>
            </div>
            {speakerCh ? (
                <CharacterHoverTip character={speakerCh} rootClassName="portrait-head-tip">
                    {head}
                </CharacterHoverTip>
            ) : (
                head
            )}
        </div>
    );
}
