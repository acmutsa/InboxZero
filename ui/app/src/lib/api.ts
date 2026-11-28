const API_URL = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

/** GET a JSON endpoint on the Python API, sending the user's login token. */
export async function apiGet<T>(
  path: string,
  token: string | null,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    signal,
  });

  if (!response.ok) {
    // FastAPI puts the error message in { "detail": "..." }.
    const body = await response.json().catch(() => null);
    throw new ApiError(
      typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status})`,
      response.status,
    );
  }

  return response.json() as Promise<T>;
}
