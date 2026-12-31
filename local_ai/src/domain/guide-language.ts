const normalize = (value: string) => ` ${value.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()} `;
export const guideText = normalize;
export const mentions = (text: string, phrases: string[]) => phrases.some(phrase => text.includes(normalize(phrase)));

export const asksForCheck = (text: string) => mentions(text, [
  'what went wrong', 'did i make a mistake', 'is this right', 'why won t it save', 'fix my mistake',
  'what s wrong', 'why did it fail', 'what did i do wrong', 'which field is missing', 'how do i fix this',
  'check my work', 'did i mess up', 'does this look right', 'can you check this', 'is this correct',
]);
