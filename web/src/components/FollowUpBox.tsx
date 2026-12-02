/** Rendered disabled until follow-ups are wired up (Task 16). */
export function FollowUpBox() {
  return (
    <div className="followup">
      <div className="followup-box">
        <label htmlFor="followup" className="sr-only">
          Follow-up for both answers
        </label>
        <textarea id="followup" rows={1} placeholder="Ask both a follow-up…" disabled />
        <button type="button" className="followup-send" aria-label="Send to both" disabled>
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M12 19V5" />
            <path d="m5 12 7-7 7 7" />
          </svg>
        </button>
      </div>
      <p className="fine centered">Both answers get the same follow-up. Voting ends the battle.</p>
    </div>
  );
}
