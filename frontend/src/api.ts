export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(path, {
    ...options,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": sessionStorage.getItem("csrf") || "",
      ...options.headers,
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    if (response.status === 401)
      window.dispatchEvent(new Event("session-expired"));
    throw new ApiError(
      response.status,
      typeof body.detail === "string"
        ? body.detail
        : "Please check your input and try again.",
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
export type User = {
  id: number;
  company_id: number;
  name: string;
  role: string;
};
export type Category = {
  system_role?: string | null;
  archived_at: string | null;
  id: number;
  name: string;
  count: number;
  description: string;
  extraction_fields: string[];
};
export type Overview = {
  company: { id: number; name: string };
  counts: {
    total: number;
    categorized: number;
    needs_review: number;
    pending: number;
  };
  categories: Category[];
  reply_mode: string;
  classification_connected: boolean;
  demo: boolean;
};
export type Mail = {
  is_unread?: boolean | null;
  provider_spam?: boolean;
  is_sample: boolean;
  id: number;
  sender: string;
  subject: string;
  preview: string;
  received_at: string;
  category: string | null;
  category_id: number | null;
  classification_status: string;
};
export type MailPage = {
  items: Mail[];
  total: number;
  page: number;
  limit: number;
};
export type Detail = {
  attachments?: {filename:string;mime_type:string;size:number}[];
  can_reply: boolean;
  email: {
    provider_spam?: boolean;
    recipients?: Record<string,string[]>;
    is_unread?: boolean | null;
    gmail_message_id: string;
    id: number;
    sender: string;
    subject: string;
    body: string;
    body_html?: string | null;
    category_id: number | null;
    received_at: string;
    account_address: string;
  };
  interpretation: null | {
    category: string;
    category_id: number;
    extracted_data: Record<string, unknown>;
    classification_status: string;
  };
  replies: {
    id: number;
    body: string;
    recipient: string;
    status: string;
    created_at: string;
  }[];
  thread: { id: number; sender: string; body: string; received_at: string }[];
};
