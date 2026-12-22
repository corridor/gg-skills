import { Navigate, useLocation, useOutletContext } from "react-router";
import type { ShellContext } from "../App";
import { SignInCard } from "../components/SignInCard";

/** Sign-in on its own page. It goes back to the page it was opened from. */
export function SignInPage() {
  const { me, meReady } = useOutletContext<ShellContext>();
  const from = (useLocation().state as { from?: string } | null)?.from;
  if (!meReady) return null;
  if (me?.name) return <Navigate to={from && from !== "/signin" ? from : "/"} replace />;
  return (
    <div className="game game-intro">
      <SignInCard title="Sign in" />
    </div>
  );
}
