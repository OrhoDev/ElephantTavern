export function isContinuationTurn(turn) {
    return Boolean(turn?.continuation);
}

export function continuationTurnLabel() {
    return 'Continue scene';
}
