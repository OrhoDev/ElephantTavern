import { useRef } from 'react';
import { UploadSimple } from '@phosphor-icons/react';
import GhostButton from '../../components/ui/GhostButton';

/**
 * Styled file picker — hides the native choose-file control.
 */
export default function StudioFileButton({
    accept,
    disabled = false,
    onPick,
    label = 'Choose file',
    fileName = '',
    className = '',
    multiple = false,
}) {
    const inputRef = useRef(null);

    return (
        <div className={`et-studio-file-pick${className ? ` ${className}` : ''}`}>
            <GhostButton
                type="button"
                className="et-studio-btn et-studio-btn--sm et-studio-file-pick__btn"
                disabled={disabled}
                onClick={() => inputRef.current?.click()}
            >
                <UploadSimple size={14} weight="bold" aria-hidden />
                <span>{label}</span>
            </GhostButton>
            {fileName ? (
                <span className="et-studio-file-pick__name" title={fileName}>{fileName}</span>
            ) : null}
            <input
                ref={inputRef}
                type="file"
                accept={accept}
                multiple={multiple}
                disabled={disabled}
                className="et-studio-hidden-input"
                onChange={(e) => {
                    const list = e.target.files;
                    e.target.value = '';
                    if (!list?.length) return;
                    if (multiple) onPick?.(Array.from(list));
                    else onPick?.(list[0] || null);
                }}
            />
        </div>
    );
}
