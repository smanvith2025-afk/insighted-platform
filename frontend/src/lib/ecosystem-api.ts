/**
 * Typed API client for Phase 8 Student Ecosystem:
 * - Student Marketplace (/api/v1/marketplace)
 * - Equipment Rentals (/api/v1/rentals)
 * - Lab Equipment Directory & Booking (/api/v1/labs)
 * - Group Purchases (/api/v1/groups)
 */

import { API_BASE_URL } from "@/lib/api";
import { ApiError, getAccessToken } from "@/lib/auth-api";

export interface EcosystemEnvelope<T> {
  data: T;
  meta: {
    currency?: string;
    total?: number;
    page?: number;
    page_size?: number;
    generated_at?: string;
    [key: string]: unknown;
  };
}

async function ecoRequest<T>(
  path: string,
  options: { method?: string; body?: unknown; auth?: boolean; formData?: FormData } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (options.auth) {
    const token = getAccessToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.formData ?? (options.body !== undefined ? JSON.stringify(options.body) : undefined),
    credentials: "include",
    cache: "no-store",
  });
  const payload = await res.json().catch(() => null);
  if (!res.ok) {
    const p = payload as { title?: string; detail?: string } | null;
    throw new ApiError({
      status: res.status,
      title: p?.title ?? `HTTP ${res.status}`,
      detail: p?.detail ?? `Request failed (${res.status})`,
    });
  }
  return payload as T;
}

// ---------------------------------------------------------------------------
// Module A — Marketplace Types & Functions
// ---------------------------------------------------------------------------

export interface MarketplaceListing {
  id: string;
  title: string;
  description: string | null;
  listing_type: string;
  condition_grade: string;
  price_inr: string;
  price_source_label: string;
  brand_name: string | null;
  model_number: string | null;
  defects_notes: string | null;
  purchase_date: string | null;
  warranty_status: string;
  warranty_evidence_note: string | null;
  coarse_location: string | null;
  image_urls: string[];
  status: string;
  moderation_status: string;
  suspicion_flags: string[];
  college_id: string;
  college_name: string | null;
  category_id: string;
  category_name: string | null;
  variant_id: string | null;
  product_slug: string | null;
  product_title: string | null;
  retail_price_inr: string | null;
  retail_price_state: string;
  seller_display_name: string;
  seller_verification_status: string;
  is_saved: boolean;
  is_owner: boolean;
  created_at: string;
  custodial_notice: string;
}

export interface MarketplaceInquiry {
  id: string;
  listing_id: string;
  listing_title: string;
  sender_display_name: string;
  recipient_display_name: string;
  is_sender: boolean;
  message: string;
  status: string;
  created_at: string;
}

export interface MarketplaceReport {
  id: string;
  listing_id: string;
  listing_title: string;
  listing_moderation_status: string;
  reason_code: string;
  details: string | null;
  status: string;
  resolution_note: string | null;
  created_at: string;
}

export async function searchMarketplaceListings(
  params: Record<string, string | number | undefined>,
): Promise<EcosystemEnvelope<MarketplaceListing[]>> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && String(v).trim() !== "") qs.set(k, String(v));
  }
  return ecoRequest(`/api/v1/marketplace/listings?${qs.toString()}`, { auth: true });
}

export const getMarketplaceListing = (id: string) =>
  ecoRequest<EcosystemEnvelope<MarketplaceListing>>(`/api/v1/marketplace/listings/${id}`, { auth: true });

export const createMarketplaceListing = (body: Record<string, unknown>) =>
  ecoRequest<EcosystemEnvelope<MarketplaceListing>>("/api/v1/marketplace/listings", {
    method: "POST",
    body,
    auth: true,
  });

export const updateMarketplaceListing = (id: string, body: Record<string, unknown>) =>
  ecoRequest<EcosystemEnvelope<MarketplaceListing>>(`/api/v1/marketplace/listings/${id}`, {
    method: "PATCH",
    body,
    auth: true,
  });

export const uploadListingImage = (id: string, file: File) => {
  const fd = new FormData();
  fd.append("file", file);
  return ecoRequest<EcosystemEnvelope<MarketplaceListing>>(`/api/v1/marketplace/listings/${id}/images`, {
    method: "POST",
    formData: fd,
    auth: true,
  });
};

export const getMyListings = () =>
  ecoRequest<EcosystemEnvelope<MarketplaceListing[]>>("/api/v1/marketplace/listings/mine", { auth: true });

export const getSavedListings = () =>
  ecoRequest<EcosystemEnvelope<MarketplaceListing[]>>("/api/v1/marketplace/listings/saved", { auth: true });

export const saveListing = (id: string, save: boolean) =>
  ecoRequest<EcosystemEnvelope<{ is_saved: boolean }>>(`/api/v1/marketplace/listings/${id}/save`, {
    method: save ? "POST" : "DELETE",
    auth: true,
  });

export const sendListingInquiry = (id: string, message: string) =>
  ecoRequest<EcosystemEnvelope<MarketplaceInquiry>>(`/api/v1/marketplace/listings/${id}/inquiries`, {
    method: "POST",
    body: { message },
    auth: true,
  });

export const getMyInquiries = () =>
  ecoRequest<EcosystemEnvelope<MarketplaceInquiry[]>>("/api/v1/marketplace/inquiries", { auth: true });

export const reportListing = (id: string, reason_code: string, details: string) =>
  ecoRequest<EcosystemEnvelope<MarketplaceReport>>(`/api/v1/marketplace/listings/${id}/report`, {
    method: "POST",
    body: { reason_code, details },
    auth: true,
  });

// ---------------------------------------------------------------------------
// Module B — Rentals Types & Functions
// ---------------------------------------------------------------------------

export interface RentalItem {
  id: string;
  listing_id: string;
  title: string;
  description: string | null;
  condition_grade: string;
  brand_name: string | null;
  model_number: string | null;
  coarse_location: string | null;
  college_id: string;
  college_name: string | null;
  category_id: string;
  category_name: string | null;
  variant_id: string | null;
  product_slug: string | null;
  retail_price_inr: string | null;
  retail_price_state: string;
  hourly_rate_inr: string | null;
  daily_rate_inr: string | null;
  weekly_rate_inr: string | null;
  semester_rate_inr: string | null;
  deposit_inr: string;
  available_from: string;
  available_until: string;
  terms_text: string | null;
  cancellation_hours_notice: number;
  is_available: boolean;
  owner_display_name: string;
  owner_verification_status: string;
  is_owner: boolean;
  custodial_notice: string;
}

export interface RentalBooking {
  id: string;
  rental_id: string;
  listing_id: string;
  listing_title: string;
  renter_display_name: string;
  owner_display_name: string;
  is_renter: boolean;
  is_owner: boolean;
  start_at: string;
  end_at: string;
  rate_basis: string;
  quoted_total_inr: string;
  deposit_inr: string;
  status: string;
  pickup_condition_note: string | null;
  return_condition_note: string | null;
  dispute_reason: string | null;
  cancelled_reason: string | null;
  created_at: string;
  custodial_notice: string;
}

export async function searchRentals(
  params: Record<string, string | number | undefined>,
): Promise<EcosystemEnvelope<RentalItem[]>> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && String(v).trim() !== "") qs.set(k, String(v));
  }
  return ecoRequest(`/api/v1/rentals?${qs.toString()}`, { auth: true });
}

export const getRentalDetail = (id: string) =>
  ecoRequest<EcosystemEnvelope<RentalItem>>(`/api/v1/rentals/${id}`, { auth: true });

export const createRental = (body: Record<string, unknown>) =>
  ecoRequest<EcosystemEnvelope<RentalItem>>("/api/v1/rentals", { method: "POST", body, auth: true });

export const requestRentalBooking = (
  rentalId: string,
  body: { start_at: string; end_at: string; rate_basis: string },
) =>
  ecoRequest<EcosystemEnvelope<RentalBooking>>(`/api/v1/rentals/${rentalId}/bookings`, {
    method: "POST",
    body,
    auth: true,
  });

export const transitionRentalBooking = (bookingId: string, target_status: string, note?: string) =>
  ecoRequest<EcosystemEnvelope<RentalBooking>>(`/api/v1/rentals/bookings/${bookingId}/transition`, {
    method: "POST",
    body: { target_status, note },
    auth: true,
  });

export const getMyRentalBookings = () =>
  ecoRequest<EcosystemEnvelope<RentalBooking[]>>("/api/v1/rentals/bookings/mine", { auth: true });

export const getOwnerRentalManagement = () =>
  ecoRequest<EcosystemEnvelope<{ listings: RentalItem[]; incoming_bookings: RentalBooking[] }>>(
    "/api/v1/rentals/manage",
    { auth: true },
  );

// ---------------------------------------------------------------------------
// Module C — Labs Types & Functions
// ---------------------------------------------------------------------------

export interface LabEquipment {
  id: string;
  college_id: string;
  college_name: string | null;
  variant_id: string | null;
  product_slug: string | null;
  name: string;
  category: string;
  asset_type: string;
  manufacturer: string | null;
  model_number: string | null;
  specifications_json: Record<string, unknown>;
  location: string | null;
  operating_condition: string;
  maintenance_status: string;
  usage_requirements: string | null;
  safety_prerequisites: string[];
  booking_restrictions: string | null;
  max_weekly_hours_per_student: number;
  requires_approval: boolean;
  is_active: boolean;
}

export interface LabBooking {
  id: string;
  lab_asset_id: string;
  lab_asset_name: string;
  college_id: string;
  requester_display_name: string;
  start_at: string;
  end_at: string;
  purpose: string | null;
  safety_acknowledged: boolean;
  staff_notes: string | null;
  is_maintenance_block: boolean;
  status: string;
  created_at: string;
}

export async function searchLabEquipment(
  params: Record<string, string | number | undefined>,
): Promise<EcosystemEnvelope<LabEquipment[]>> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && String(v).trim() !== "") qs.set(k, String(v));
  }
  return ecoRequest(`/api/v1/labs/equipment?${qs.toString()}`);
}

export const getLabEquipment = (id: string) =>
  ecoRequest<EcosystemEnvelope<LabEquipment>>(`/api/v1/labs/equipment/${id}`);

export const getLabSlots = (id: string) =>
  ecoRequest<EcosystemEnvelope<Array<{ booking_id: string; start_at: string; end_at: string; status: string }>>>(
    `/api/v1/labs/equipment/${id}/slots`,
  );

export const createLabBooking = (
  equipmentId: string,
  body: { start_at: string; end_at: string; purpose: string; safety_acknowledged: boolean },
) =>
  ecoRequest<EcosystemEnvelope<LabBooking>>(`/api/v1/labs/equipment/${equipmentId}/bookings`, {
    method: "POST",
    body,
    auth: true,
  });

export const getMyLabBookings = () =>
  ecoRequest<EcosystemEnvelope<LabBooking[]>>("/api/v1/labs/bookings/mine", { auth: true });

export const cancelLabBooking = (bookingId: string) =>
  ecoRequest<EcosystemEnvelope<LabBooking>>(`/api/v1/labs/bookings/${bookingId}/cancel`, {
    method: "POST",
    auth: true,
  });

export const getStaffLabBookings = () =>
  ecoRequest<EcosystemEnvelope<LabBooking[]>>("/api/v1/labs/manage/bookings", { auth: true });

export const decideLabBooking = (bookingId: string, decision: string, staff_notes?: string) =>
  ecoRequest<EcosystemEnvelope<LabBooking>>(`/api/v1/labs/bookings/${bookingId}/decide`, {
    method: "POST",
    body: { decision, staff_notes },
    auth: true,
  });

export const createLabEquipment = (body: Record<string, unknown>) =>
  ecoRequest<EcosystemEnvelope<LabEquipment>>("/api/v1/labs/equipment", {
    method: "POST",
    body,
    auth: true,
  });

export const createMaintenanceBlock = (
  equipmentId: string,
  body: { start_at: string; end_at: string; reason: string },
) =>
  ecoRequest<EcosystemEnvelope<LabBooking>>(`/api/v1/labs/equipment/${equipmentId}/maintenance-blocks`, {
    method: "POST",
    body,
    auth: true,
  });

// ---------------------------------------------------------------------------
// Module D — Group Purchases Types & Functions
// ---------------------------------------------------------------------------

export interface GroupBuyItem {
  id: string;
  title: string;
  description: string | null;
  college_id: string;
  college_name: string | null;
  variant_id: string | null;
  product_slug: string | null;
  product_title: string | null;
  model_number: string | null;
  retail_price_inr: string | null;
  retail_price_state: string;
  bom_items: Array<{
    title: string;
    model_number?: string | null;
    quantity: number;
    unit_price_inr?: string | null;
    slot_role?: string | null;
    auto_added_accessory?: boolean;
  }>;
  moq: number;
  max_participants: number;
  participant_count: number;
  total_pledged_quantity: number;
  progress_pct: number;
  estimated_unit_price_inr: string | null;
  confirmed_quote_price_inr: string | null;
  price_confirmed: boolean;
  quote_seller_name: string | null;
  quote_provenance_note: string | null;
  max_contribution_inr: string | null;
  invite_code: string | null;
  deadline_at: string;
  status: string;
  is_creator: boolean;
  is_member: boolean;
  my_pledge_quantity: number | null;
  custodial_notice: string;
}

export async function searchGroupBuys(
  params: Record<string, string | number | undefined>,
): Promise<EcosystemEnvelope<GroupBuyItem[]>> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && String(v).trim() !== "") qs.set(k, String(v));
  }
  return ecoRequest(`/api/v1/groups?${qs.toString()}`, { auth: true });
}

export const getGroupBuy = (id: string) =>
  ecoRequest<EcosystemEnvelope<GroupBuyItem>>(`/api/v1/groups/${id}`, { auth: true });

export const createGroupBuy = (body: Record<string, unknown>) =>
  ecoRequest<EcosystemEnvelope<GroupBuyItem>>("/api/v1/groups", { method: "POST", body, auth: true });

export const joinGroupBuy = (id: string, quantity: number, max_budget_inr?: string) =>
  ecoRequest<EcosystemEnvelope<GroupBuyItem>>(`/api/v1/groups/${id}/join`, {
    method: "POST",
    body: { quantity, max_budget_inr: max_budget_inr || null },
    auth: true,
  });

export const withdrawGroupBuy = (id: string) =>
  ecoRequest<EcosystemEnvelope<GroupBuyItem>>(`/api/v1/groups/${id}/withdraw`, {
    method: "POST",
    auth: true,
  });

export const transitionGroupBuy = (id: string, body: Record<string, unknown>) =>
  ecoRequest<EcosystemEnvelope<GroupBuyItem>>(`/api/v1/groups/${id}/transition`, {
    method: "POST",
    body,
    auth: true,
  });

export const getMyGroups = () =>
  ecoRequest<EcosystemEnvelope<GroupBuyItem[]>>("/api/v1/groups/mine", { auth: true });
