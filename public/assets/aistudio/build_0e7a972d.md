# Krikbuzz Live — Frontend Design Specification

## 1. Project Objective

Design a polished, modern, responsive cricket live-score platform called **Krikbuzz Live**.

The application should provide an immersive cricket match experience, combining live scores, ball-by-ball updates, match statistics, predictions, leaderboards, fan chat and an AI match assistant.

The design should feel like a professional sports product rather than a generic dashboard.

Focus on visual quality, usability, information hierarchy and responsive layouts.

Build the frontend only. Use realistic mock data and simulated interactions. Do not implement backend services or APIs.

## 2. Design Direction

**Visual identity:** Modern sports broadcasting platform.

**Design characteristics:**
- Dark-first interface.
- Deep charcoal and near-black backgrounds.
- Vibrant lime-green accent colour.
- White primary text and muted grey secondary text.
- Subtle borders and restrained gradients.
- Clean typography.
- Compact but readable score displays.
- Smooth transitions and micro-interactions.

Avoid excessive gradients, glowing effects, oversized cards and generic AI-dashboard aesthetics.

The interface should feel closer to a premium sports broadcasting application.

### Suggested colour palette

| Element | Colour |
|---|---|
| Main background | #090D12 |
| Secondary background | #111820 |
| Card background | #151E27 |
| Border | #25313D |
| Primary accent | #B8F34A |
| Primary text | #F5F7FA |
| Secondary text | #8995A3 |
| Success | #39D98A |
| Danger | #FF5C65 |
| Warning | #F5B942 |

### Typography

Use Inter, Geist or a similar modern sans-serif font.

Use tabular numerals for scores, statistics and timers.

## 3. Application Layout

Create a responsive application with:

- Persistent top navigation.
- Main content area.
- Optional contextual sidebar on desktop.
- Bottom navigation or compact navigation on mobile.

### Top navigation

Include:

- Krikbuzz Live logo.
- Home.
- Live Matches.
- Predictions.
- Leaderboard.
- Login/Profile.

Add a prominent LIVE indicator when a match is in progress.

The navigation should remain compact and unobtrusive.

## 4. Home Page

The home page should immediately communicate what is happening in cricket.

### Hero section

Create a prominent live match section.

Display:

- LIVE status.
- Team logos or initials.
- Team names.
- Current score.
- Overs.
- Current run rate.
- Match situation.
- View Match Centre button.

Use a strong visual hierarchy. Scores should be the most prominent information.

### Match listings

Display separate sections for:

- Live matches.
- Upcoming matches.
- Completed matches.

Each match card should include:

- Team identities.
- Scores where applicable.
- Match status.
- Tournament name.
- Match result or current situation.

Use compact match cards with clear spacing.

## 5. Live Match Centre

This is the most important screen in the application.

Design it as a premium live cricket experience.

### A. Scoreboard

The top section should contain:

- Both teams.
- Team logos or initials.
- Current score.
- Wickets.
- Overs.
- Run rate.
- Required run rate when chasing.
- Target.
- Match status.

Use large, readable score typography.

Include a subtle animated live indicator.

### B. Current Batters

Display two batter rows.

Include:

- Player name.
- Runs.
- Balls faced.
- Fours.
- Sixes.
- Strike rate.

Clearly identify the striker.

### C. Current Bowler

Display:

- Bowler name.
- Overs.
- Maidens.
- Runs conceded.
- Wickets.
- Economy.

### D. Recent Deliveries

Create a horizontal ball-by-ball strip.

Examples:

`0 | 1 | 4 | W | 2 | 6`

Use different visual treatments for:

- Dot balls.
- Singles and doubles.
- Boundaries.
- Sixes.
- Wickets.
- Extras.

Allow users to visually identify important deliveries immediately.

### E. Match Tabs

Include:

- Commentary.
- Scorecard.
- Statistics.
- Predictions.

The selected tab should have a clear active state.

### F. Commentary Feed

Show chronological delivery commentary.

Each item should include:

- Over and ball number.
- Delivery result.
- Commentary text.
- Optional AI-generated commentary label.

Wickets and major events should be visually highlighted.

## 6. Predictions Interface

Create an engaging over-prediction experience.

### Prediction card

Display:

- Current over.
- Upcoming over.
- Prediction status.
- Three selectable options.

Options:

- 0–5 runs.
- 6–10 runs.
- 11+ runs.

The selection should be visually obvious.

Include a Submit Prediction button.

After submission, show:

- Selected prediction.
- Locked status.
- Actual result once the over finishes.
- Points awarded.

Use distinct states for:

- Available.
- Selected.
- Submitted.
- Locked.
- Result revealed.

Avoid cluttering the card with unnecessary explanations.

## 7. Leaderboard

Design a competitive leaderboard.

Display:

- Rank.
- Player avatar.
- Username.
- Total points.
- Correct predictions.

Highlight the top three positions without making the rest of the leaderboard difficult to scan.

Include:

- Global leaderboard.
- Match-specific leaderboard.

Make the current user's row visually distinct.

## 8. Fan Chat

Create a real-time chat interface.

Include:

- User avatars.
- Usernames.
- Message timestamps.
- Message bubbles.
- Message input.
- Send button.

Use compact message spacing.

Highlight system messages for major match events.

Include visual feedback for rate limits and rejected messages.

Do not make the chat visually dominate the match scoreboard.

## 9. Ask Match — AI Assistant

Create a dedicated AI assistant panel.

It should feel like a cricket analyst rather than a generic chatbot.

Include:

- Assistant identity.
- Suggested questions.
- Conversation history.
- Input field.
- Send button.
- Loading indicator.

Suggested questions:

- How is the current batter performing?
- What happened in the previous over?
- Who is the most economical bowler?
- What is the current run rate?
- How many runs are required to win?

AI responses should use readable formatting and emphasize relevant statistics.

Display a subtle label indicating that answers are based on match data.

## 10. Profile and Authentication

Create clean login and registration screens.

### Login

- Email.
- Password.
- Login button.
- Register link.

### Registration

- Username.
- Email.
- Password.
- Confirm password.
- Create account button.

### Profile

Display:

- Avatar.
- Username.
- Total prediction points.
- Predictions made.
- Correct predictions.
- Accuracy percentage.
- Recent prediction history.

## 11. Responsive Design

The interface must work well on:

- Desktop.
- Laptop.
- Tablet.
- Mobile.

### Desktop

Use a multi-column match centre layout.

The main match information should receive the most space. Predictions, chat and AI assistant can occupy secondary columns or contextual panels.

### Mobile

Prioritize:

1. Scoreboard.
2. Recent deliveries.
3. Commentary.
4. Predictions.
5. Statistics.
6. Chat and Ask Match.

Avoid horizontal overflow.

Use touch-friendly controls and compact navigation.

## 12. Interactions and Animations

Implement realistic frontend-only interactions.

Examples:

- Live score changes using mock events.
- Recent delivery strip updates.
- Tab switching.
- Prediction selection and submission.
- Leaderboard navigation.
- Chat message submission.
- Ask Match simulated responses.
- Profile dropdown.
- Mobile navigation.

Use subtle animations for score changes, new deliveries and major match events.

Do not overuse animation.

## 13. Required UI States

Every interactive section should have:

- Loading state.
- Empty state.
- Error state.
- Success state.
- Disabled state where applicable.

Use skeleton loaders where appropriate.

Ensure sufficient colour contrast and keyboard accessibility.

## 14. Technical Requirements

- Next.js.
- React.
- TypeScript.
- Tailwind CSS.
- shadcn/ui.
- Lucide icons.

Use reusable components.

Keep components modular and maintainable.

Use mock data stored separately from UI components.

Keep frontend state management simple.

Do not implement backend APIs, database logic, authentication services, WebSocket servers or AI integrations.

All interactions should be demonstrated using mock data and local frontend state.

## 15. Expected Deliverable

Produce a complete, polished, responsive frontend prototype.

The result should include:

1. Home page.
2. Live match centre.
3. Scorecard and commentary.
4. Predictions interface.
5. Leaderboard.
6. Fan chat.
7. Ask Match assistant.
8. Login and registration.
9. Profile page.

The most important deliverable is the **Live Match Centre**.

Invest the most design effort there.

The final interface should look like a product that could realistically be launched as a commercial cricket platform, not a hackathon prototype.