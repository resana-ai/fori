/** Shapes of the public API's answers this app reads (the API types them as open objects). */

export interface Money {
  amount: number;
  currency: "IRR";
}

export interface Opening {
  opening_id: string;
  requisition_id: string;
  slug: string;
  status: "open" | "paused" | "closed";
  title: string;
  description: string;
  company: { name: string; verified: boolean };
  branch: {
    id: string;
    name: string;
    city: string | null;
    district: string | null;
    address_text: string;
    map_url: string | null;
  };
  employment_label: string;
  pay: { display: string; min: Money; max: Money | null; period: string; insurance: boolean };
  shifts: { key: string; label: string; includes_night_hours: boolean }[];
  required_documents: { type: string; label: string }[];
  rules: { type: string; candidate_text: string }[];
  ordering_text: string;
  deadline_display: string | null;
  questions: {
    max_branch_choices: number;
    branches: { branch_id: string; name: string; district: string | null }[];
    shifts: { key: string; label: string; includes_night_hours: boolean }[];
    ask_shift_count: boolean;
    experience_bands: string[];
    documents_to_declare?: { type: string; label: string }[];
    custom?: { key: string; question: string }[];
  } | null;
  other_openings: { slug: string; title: string; branch_name: string; district: string | null; pay: string }[];
  notice_version: string;
  job_posting: Record<string, unknown>;
}

export interface SlotChoice {
  slot_id: string;
  branch_id: string;
  branch_name?: string;
  kind: string;
  starts_at: string;
  display: string;
  seats_left?: number;
  trial_pay?: Money;
}

export interface BookingView {
  booking_id: string;
  status: string;
  slot: SlotChoice;
  branch: { id: string; name: string; address_text: string; map_url: string | null };
  reschedules_left: number;
  hold_expires_at: string | null;
  confirmation: string | null;
  qr_token?: string;
  /** The same token as a QR (SVG) for the branch manager to scan. */
  qr_svg?: string;
  proposed?: SlotChoice | null;
  alternatives?: SlotChoice[];
}

export interface Card {
  application_id: string;
  title: string;
  status: string;
  status_label: string;
  verdicts: {
    branch_id: string;
    branch_name: string;
    result: string;
    booking_open?: boolean;
    candidate_text?: string;
    rule_type?: string;
  }[];
  booking: BookingView | null;
  rebook_allowed: boolean;
  waitlist: {
    entry_id: string;
    branch_id: string;
    branch_name: string;
    status: string;
    offer_expires_at: string | null;
  }[];
  documents: {
    request_id: string;
    due_at: string | null;
    items: { doc_type: string; label: string; status: string }[];
  }[];
  offer: { offer_id: string; status: string; expires_at: string | null } | null;
  review: { status: string; answer: string | null; due_at: string | null } | null;
  transfer_offer: { branch_id: string } | null;
  /** Where "fix my answer" starts: an open ad of the same hiring round and the current answers. */
  fix: {
    slug: string;
    branch_prefs: string[];
    shift_availability: string[];
    answers: Record<string, string | number>;
  } | null;
  actions: { fix_answers: boolean; human_review: boolean; book: boolean; withdraw: boolean };
}

export interface Portal {
  first_name: string;
  phone_masked: string;
  pool: { opt_in: boolean; until: string | null };
  applications: Card[];
  current_application_id: string;
}

export interface OfferView {
  role_title: string;
  branch: { name: string };
  shift_label: string;
  pay: { display: string; insurance: boolean };
  contract_type: string;
  start_display: string;
  expires_at: string | null;
  status: string;
}

export interface DocumentsView {
  title: string;
  branch_name: string;
  status: string;
  due_at: string | null;
  items: {
    item_id: string;
    doc_type: string;
    label: string;
    status: string;
    review_note: string | null;
    files: { name: string; size: number; scan: string }[];
  }[];
}
