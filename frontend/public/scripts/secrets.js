/**
 * Generated SillyTavern compatibility surface for /scripts/secrets.js.
 * Names only — delegates implemented hooks to /et-st/impl.js and stubs the rest.
 */
import * as __impl from "/et-st/impl.js";

export const SECRET_KEYS = __impl.SECRET_KEYS;
export const canViewSecrets = __impl.canViewSecrets;
export const checkOpenRouterAuth = __impl.__etStub("scripts/secrets.js", "checkOpenRouterAuth");
export const deleteSecret = __impl.deleteSecret;
export const findSecret = __impl.findSecret;
export const getSecretLabelById = __impl.__etStub("scripts/secrets.js", "getSecretLabelById");
export const initSecrets = __impl.__etStub("scripts/secrets.js", "initSecrets");
export const readSecretState = __impl.readSecretState;
export const renameSecret = __impl.__etStub("scripts/secrets.js", "renameSecret");
export const resolveSecretKey = __impl.__etStub("scripts/secrets.js", "resolveSecretKey");
export const rotateSecret = __impl.__etStub("scripts/secrets.js", "rotateSecret");
export const secret_state = __impl.secret_state;
export const updateSecretDisplay = __impl.__etStub("scripts/secrets.js", "updateSecretDisplay");
export const writeSecret = __impl.writeSecret;
