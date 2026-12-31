import { forwardApiRequest } from "@/lib/proxy";
import { getApiBaseUrl } from "@/lib/server-config";

export const dynamic = "force-dynamic";

type RouteContext = {
  params: Promise<{ path: string[] }>;
};

async function handle(request: Request, context: RouteContext): Promise<Response> {
  const { path } = await context.params;
  return forwardApiRequest(request, path, { baseUrl: getApiBaseUrl() });
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const PUT = handle;
export const DELETE = handle;
export const HEAD = handle;
