/** In-app prompt guide. The settings form stays labels and controls. */

export const PROMPT_GUIDE_SECTIONS = [
    {
        id: 'stack',
        title: 'How the instructions stack',
        paragraphs: [
            'Play sends several instruction layers with every turn. They do different jobs, and editing one does not replace the others.',
            'Settings → Prompts is the engine layer. It is the standing prose for the narrator, the NPC planner, the analyst that writes durable changes, and the Studio writer. It applies to every chat on this computer, starting with the next message you send. It does not rewrite turns that are already in the log.',
            'A world’s narrator orders (Studio, the world directive) come after the engine style block so they set voice for that world. Character personality, speech, and goals travel inside the turn, because the cast changes from scene to scene. Writing style, above this panel, only sets the signs you use for action, speech, and thought.',
            'Talk uses the character sandbox’s own directive. It does not read these prompts.',
        ],
    },
    {
        id: 'narrator',
        title: 'Narrator',
        paragraphs: [
            'The narrator writes the scene after your line. One system message is built from these blocks, in order: Kernel, your writing markers, one scene protocol, Style, then the world’s narrator orders.',
        ],
        bullets: [
            'Kernel is who the narrator is and the hard rules: the player’s character is already acted, gear comes from the scene, resolved NPC outcomes stand, and private thoughts are not heard. Craft lines under those rules cover answering the topic, following the world’s narrator orders, and moving the story. {user_character} is filled with the active character’s name.',
            'Style is a short guardrail. Voice and density come from the world’s narrator orders.',
            'Combat, Dramatic, and Social are the scene protocol. Only one is sent. Combat is the default kinetic scene. Dramatic is used when techniques and inventory are both off. Social is conversation with no fight.',
            'A blank block is left out. Reset puts the shipped text back. On a small model, an unedited Style block is shortened automatically. Once you edit Style, your text is sent even on that shorter path.',
        ],
    },
    {
        id: 'planner',
        title: 'Planner',
        paragraphs: [
            'Decision is the NPC planner. It runs before narration and chooses what each acting NPC does. The prose covers loyalty, hostility, techniques, and the rule that a beat is a note for the narrator, not a spoken line.',
            'The JSON shape is fixed and shown under the text as Intent JSON. The live turn fills in who is allowed to act. Python drops unknown actors, duplicate actions, and extra fields.',
        ],
    },
    {
        id: 'analyst',
        title: 'Analyst',
        paragraphs: [
            'After the scene is written, the analyst proposes durable changes: inventory, location, relations, techniques, itinerary. Python checks those proposals before anything is saved. Illegal ids and missing permissions are dropped. Tone is not one of those changes.',
        ],
        bullets: [
            'Extractor is the analyst’s role: return changes that match the schema, use real names, and skip a turn that truly changed nothing.',
            'What sticks between turns is a place, a possession, a relationship, or a clock change. A feeling in the prose stays in the prose.',
            'Combat notes keep injuries the combat math already applied from being recorded twice.',
            'Validator reads a proposed change and flags contradictions.',
            'Attribute keys, shown under those blocks, are the names Python stores. Instructions can change when a key is emitted. They cannot rename the key.',
        ],
    },
    {
        id: 'studio-clock',
        title: 'Studio and time skip',
        paragraphs: [
            'Prose craft is sent to Studio when it writes sample dialogue, a first message, a world directive, or narrator voice. It is not sent to the narrator, the planner, or the analyst.',
            'Time skip is the policy for whether story time actually moved: a performed cut or montage counts, and plans, invitations, and scheduling do not. The play path folds this prose into the analyst when a turn looks like a time jump. The JSON for that jump is added by the engine.',
        ],
    },
    {
        id: 'fixed',
        title: 'What stays fixed',
        paragraphs: [
            'XML tags in the text, and {user_character}, stay as they are. They name the parts of the turn. The grey text under the editor is the reply shape, the planner JSON, or the analyst keys, and that stays fixed too.',
            'A line in the editable text that fights a locked block loses. If the model still answers in the wrong shape, that turn uses the usual repair: narration is cleaned up, an NPC plan comes back empty, or nothing durable is saved.',
        ],
    },
];
