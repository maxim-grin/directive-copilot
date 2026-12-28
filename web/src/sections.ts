/** Whether the run page lists the sections search found: admins only. */
export function canSeeSections(role: string): boolean {
  return role === "admin";
}
