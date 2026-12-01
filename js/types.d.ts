// Shared shapes for type checking only (npm run typecheck); the app ships plain JavaScript.

interface Lot { id: string; crop: string; quantity: number; unit: string; grade: string; harvestDate?: string; location?: string; status?: string; userPhoto?: string; askingPrice?: number }
interface Offer { id: string; lotId: string; farmerLotId?: string | null; crop: string; farmer: string; quantity: number; unit: string; price: number; amount: number; status: string; date: string; buyer?: string; buyerId?: string | null }
interface Order { id: string; lotId: string; crop: string; quantity: number; unit: string; buyer: string; rate: number; amount: number; stage: number; date: string }
interface Grievance { id: string; ownerPhone?: string; type: string; description: string; ref?: string; status: string; createdAt: string; history?: { status: string; at: string }[] }
interface SellOption { id: string; label: string; buyer: string; buyerId: string | null; basePrice: number; transport: number; commission: number; storage: number; net?: number; best?: boolean; verified: boolean; reliability: number; reasons: string[]; distance?: string; pickup?: string }
interface Reason { key: string; params: Record<string, string | number> }

interface Window { SpeechRecognition?: new () => any; webkitSpeechRecognition?: new () => any }

// The views look elements up by id inside templates they have just rendered, so lookups are typed loosely:
// the checker is here to catch wrong names and shapes in the app's own code, not to re-prove the markup.
interface ParentNode { querySelector(selectors: string): any; querySelectorAll(selectors: string): NodeListOf<any> }
interface EventTarget { closest?(selectors: string): any }
interface Event { detail?: any }
