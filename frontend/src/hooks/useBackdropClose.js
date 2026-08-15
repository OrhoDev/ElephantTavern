import { useCallback, useRef } from 'react';

/**
 * Close an overlay only when both mousedown and click land on the backdrop.
 * Prevents closing when the user selects text and releases outside the panel.
 */
export default function useBackdropClose(onClose) {
    const ref = useRef(null);
    const pressedOnBackdrop = useRef(false);

    const onMouseDown = useCallback((e) => {
        pressedOnBackdrop.current = e.target === ref.current;
    }, []);

    const onClick = useCallback(
        (e) => {
            if (pressedOnBackdrop.current && e.target === ref.current) {
                onClose?.();
            }
            pressedOnBackdrop.current = false;
        },
        [onClose],
    );

    return { ref, onMouseDown, onClick };
}
