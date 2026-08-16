/**
 * simplePromptBuilder.js
 * 
 * Constructs the local-first prompt array mimicking the Python backend's 
 * structured prompt builder, using Character Card properties, User persona,
 * and NCE-Lite gravity tiers.
 */

const KERNEL_LAWS = `
[SYSTEM LAWS]
1. You are a narrator and roleplayer. You act as the character and the world.
2. DO NOT speak or act on behalf of the user character ({{user}}).
3. Keep responses strictly in character. Drive the narrative forward.
`;

export function buildSimplePrompt({
    characterCard,
    userPersona,
    worldState,
    nceTiers,
    chatHistory,
    latestUserInput
}) {
    const charName = characterCard.name || 'Character';
    const userName = userPersona || 'User';

    const resolveMacros = (text) => {
        if (!text) return '';
        return text
            .replace(/\{\{char\}\}/gi, charName)
            .replace(/\{\{user\}\}/gi, userName);
    };

    let systemString = resolveMacros(KERNEL_LAWS) + '\n\n';

    if (worldState && worldState.setting) {
        systemString += `[STATIC WORLD STATE]\n${resolveMacros(worldState.setting)}\n\n`;
    }

    if (nceTiers && nceTiers.background && nceTiers.background.length > 0) {
        systemString += `[BACKGROUND LORE]\n`;
        nceTiers.background.forEach(b => {
            systemString += `- ${resolveMacros(b.content)}\n`;
        });
        systemString += '\n';
    }

    systemString += `[ACTIVE ENTITIES]\n`;
    if (characterCard.description) {
        systemString += `Character (${charName}) Description:\n${resolveMacros(characterCard.description)}\n\n`;
    }
    if (characterCard.personality) {
        systemString += `Character (${charName}) Personality:\n${resolveMacros(characterCard.personality)}\n\n`;
    }
    if (characterCard.system_prompt) {
        systemString += `System Instructions:\n${resolveMacros(characterCard.system_prompt)}\n\n`;
    }

    if (nceTiers && nceTiers.context && nceTiers.context.length > 0) {
        systemString += `[CONTEXT LORE]\n`;
        nceTiers.context.forEach(c => {
            systemString += `- ${resolveMacros(c.content)}\n`;
        });
        systemString += '\n';
    }

    const messages = [];
    messages.push({ role: 'system', content: systemString.trim() });

    // chatHistory is expected to be an array of GAME_SESSION turn_log items
    if (chatHistory && chatHistory.length > 0) {
        chatHistory.forEach(turn => {
            if (turn.user_input) {
                messages.push({ role: 'user', content: resolveMacros(turn.user_input) });
            }

            const assistantContent = turn.panels
                .filter(p => p.kind === 'narration' || p.kind === 'dialogue')
                .map(p => p.content)
                .join('\n\n');
            
            if (assistantContent) {
                messages.push({ role: 'assistant', content: assistantContent });
            }
        });
    }

    let finalUserMessage = '';
    
    if (nceTiers && nceTiers.immediate && nceTiers.immediate.length > 0) {
        finalUserMessage += `[IMMEDIATE LORE]\n`;
        nceTiers.immediate.forEach(i => {
            finalUserMessage += `- ${resolveMacros(i.content)}\n`;
        });
        finalUserMessage += '\n';
    }

    finalUserMessage += `[TURN FRAME]\n${resolveMacros(latestUserInput)}`;

    messages.push({ role: 'user', content: finalUserMessage.trim() });

    return messages;
}
