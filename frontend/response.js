const checkinStatuses = new Set(['accepted', 'duplicate', 'invalid', 'not_confirmed', 'expired']);

export async function readJsonResponse(response) {
  try {
    return await response.json();
  } catch {
    throw new Error('The server response could not be read. The outcome is unknown.');
  }
}

export function validateCheckinResult(data) {
  if (!data || typeof data !== 'object' || Array.isArray(data) || !checkinStatuses.has(data.status)) {
    throw new Error('The server did not return a recognised check-in result. The outcome is unknown.');
  }
  return data;
}
