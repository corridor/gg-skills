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
  render(<FollowUpBox chatId="b1" mode="follow-up" onSent={onSent} onConflict={vi.fn()} />);
  const box = screen.getByLabelText("Follow-up for both answers");
  await userEvent.type(box, "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  await waitFor(() => expect(onSent).toHaveBeenCalled());
  expect(send).toHaveBeenCalledWith("b1", "Add a footer");
  expect(box).toHaveValue("");
});

test("send is disabled until something is typed", async () => {
  render(<FollowUpBox chatId="b1" mode="follow-up" onSent={vi.fn()} onConflict={vi.fn()} />);
  const button = screen.getByRole("button", { name: "Send to both" });
  expect(button).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Follow-up for both answers"), "   ");
  expect(button).toBeDisabled();
});

test.each([
  [new ApiError(409, { error: "follow_up_closed" }), "Follow-ups are closed for this chat."],
  [new ApiError(422, { error: "moderation", reason: "Asks for malware." }), "Asks for malware."],
  [new ApiError(429, { error: "daily_limit" }), "You've reached today's limit."],
  [new ApiError(503, { error: "paused" }), "Chats are paused for today. Please try again tomorrow."],
  [
    new ApiError(503, { error: "moderation_unavailable" }),
    "Task screening is unavailable right now. Please try again shortly.",
  ],
])("shows a message for %s and keeps the text", async (err, message) => {
  send.mockRejectedValue(err);
  render(<FollowUpBox chatId="b1" mode="follow-up" onSent={vi.fn()} onConflict={vi.fn()} />);
  const box = screen.getByLabelText("Follow-up for both answers");
  await userEvent.type(box, "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(box).toHaveValue("Add a footer");
});

test("another conflict hands back to the page", async () => {
  send.mockRejectedValue(new ApiError(409, { error: "not_ready" }));
  const onConflict = vi.fn();
  render(<FollowUpBox chatId="b1" mode="follow-up" onSent={vi.fn()} onConflict={onConflict} />);
  await userEvent.type(screen.getByLabelText("Follow-up for both answers"), "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  await waitFor(() => expect(onConflict).toHaveBeenCalled());
});

test("a signed-out send goes to sign-in", async () => {
  send.mockRejectedValue(new ApiError(401, { error: "login_required" }));
  render(<FollowUpBox chatId="b1" mode="follow-up" onSent={vi.fn()} onConflict={vi.fn()} />);
  await userEvent.type(screen.getByLabelText("Follow-up for both answers"), "Add a footer");
  await userEvent.click(screen.getByRole("button", { name: "Send to both" }));
  await waitFor(() => expect(api.signIn).toHaveBeenCalled());
});

test("while the answers are written the bar stays, with a stop button instead of send", async () => {
  const onStop = vi.fn();
  render(<FollowUpBox chatId="b1" mode="running" onSent={vi.fn()} onConflict={vi.fn()} onStop={onStop} />);
  expect(screen.queryByRole("button", { name: "Send to both" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(onStop).toHaveBeenCalled();
  expect(send).not.toHaveBeenCalled();
});

test("once the chat is over the bar starts a new chat with what was typed", async () => {
  const onNewChat = vi.fn();
  render(
    <FollowUpBox chatId="b1" mode="new-chat" onSent={vi.fn()} onConflict={vi.fn()} onNewChat={onNewChat} />,
  );
  await userEvent.type(screen.getByLabelText("Task for a new chat"), "Make a deck");
  await userEvent.click(screen.getByRole("button", { name: "Start a new chat" }));
  expect(onNewChat).toHaveBeenCalledWith("Make a deck");
  expect(send).not.toHaveBeenCalled();
});
