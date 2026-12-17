import { useEffect } from "react";
import { Navigate, useLocation, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { SignInCard } from "../components/SignInCard";
import { forgetReturn, returnedDraft } from "../draft";

/**
 * Sign-in on its own page. It goes back to where it was opened from: the page a link named, or Test a skill with what
 * was typed there.
 */
export function SignInPage() {
  const { me, meReady } = useOutletContext<ShellContext>();
  const from = (useLocation().state as { from?: string } | null)?.from;
  useEffect(() => {
    if (from) forgetReturn();
  }, [from]);
  if (!meReady) return null;
  if (me?.name) {
    const back = from && from !== "/signin" ? from : returnedDraft() ? "/test" : "/";
    return <Navigate to={back} replace />;
  }
  return (
    <div className="game game-intro">
      <SignInCard title="Sign in" />
    </div>
  );
}
