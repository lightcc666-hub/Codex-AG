// Defensive projections for form display only. Submit retains the original JSON
// text and API validation; these projections never normalize a request silently.
export type ProtocolObject = Record<string, unknown>;
const isObject = (value: unknown): value is ProtocolObject => value !== null && typeof value === 'object' && !Array.isArray(value);
function parse(raw: string): unknown {try {return JSON.parse(raw);}catch{return undefined;}}
export function protocolObject(raw: string): ProtocolObject {const value=parse(raw);return isObject(value)?value:{};}
export function protocolPolicies(raw: string): ProtocolObject[] {const value=parse(raw);return Array.isArray(value)?value.filter(isObject):[];}
export function protocolScalar(value: unknown): string | number {return typeof value === 'string' || (typeof value === 'number' && Number.isFinite(value)) ? value : '';}
