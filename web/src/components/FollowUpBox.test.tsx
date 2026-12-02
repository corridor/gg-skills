import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as api from "../api";
import { ApiError } from "../api";
import { FollowUpBox } from "./FollowUpBox";

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  sendFollowUp: vi.fn(),
  signIn: vi.fn(),
}));

const send = vi.mocked(api.sendFollowUp);

beforeEach(() => {
  vi.clearAllMocks();
});

test("sending calls the API and clears the box", async () => {
  send.mockResolvedValue({ turn: 2 });
  const onSent = vi.fn();
  render(<FollowUpBox battleId="b1" onSent={onSent} onConflict={vi.fn()} />);
  const box = screen.getByLabelText("Follow-up for both answers");
  await userEvent.type(box, "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  await waitFor(() => expect(onSent).toHaveBeenCalled());
  expect(send).toHaveBeenCalledWith("b1", "Add a footer");
  expect(box).toHaveValue("");
});

test("send is disabled until something is typed", async () => {
  render(<FollowUpBox battleId="b1" onSent={vi.fn()} onConflict={vi.fn()} />);
  const button = screen.getByRole("button", { name: "Send to both" });
  expect(button).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Follow-up for both answers"), "   ");
  expect(button).toBeDisabled();
});

test.each([
  [new ApiError(409, { error: "follow_up_closed" }), "Follow-ups are closed for this battle."],
  [new ApiError(422, { error: "moderation", reason: "Asks for malware." }), "Asks for malware."],
  [new ApiError(429, { error: "daily_limit" }), "You've reached today's limit."],
  [new ApiError(503, { error: "paused" }), "Battles are paused for today. Please try again tomorrow."],
  [
    new ApiError(503, { error: "moderation_unavailable" }),
    "Task screening is unavailable right now. Please try again shortly.",
  ],
])("shows a message for %s and keeps the text", async (err, message) => {
  send.mockRejectedValue(err);
  render(<FollowUpBox battleId="b1" onSent={vi.fn()} onConflict={vi.fn()} />);
  const box = screen.getByLabelText("Follow-up for both answers");
  await userEvent.type(box, "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(box).toHaveValue("Add a footer");
});

test("another conflict hands back to the page", async () => {
  send.mockRejectedValue(new ApiError(409, { error: "not_ready" }));
  const onConflict = vi.fn();
  render(<FollowUpBox battleId="b1" onSent={vi.fn()} onConflict={onConflict} />);
  await userEvent.type(screen.getByLabelText("Follow-up for both answers"), "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  await waitFor(() => expect(onConflict).toHaveBeenCalled());
});

test("a signed-out send goes to sign-in", async () => {
  send.mockRejectedValue(new ApiError(401, { error: "login_required" }));
  render(<FollowUpBox battleId="b1" onSent={vi.fn()} onConflict={vi.fn()} />);
  await userEvent.type(screen.getByLabelText("Follow-up for both answers"), "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  await waitFor(() => expect(api.signIn).toHaveBeenCalled());
});
