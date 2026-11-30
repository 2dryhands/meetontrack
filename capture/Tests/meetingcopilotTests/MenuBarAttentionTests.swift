import Foundation
import Testing

@testable import meetingcopilot

/// MEETONTRACK-189 P2-21: delivery and capture problems reach the menu bar,
/// which needs no notification permission.
@MainActor
struct MenuBarAttentionTests {
    @Test("Undelivered reports and stuck recordings make one line; a clean health makes none")
    func deliveryLine() {
        #expect(DeliveryAttention.line(delivery: ["undelivered": [], "stuck_recordings": []]) == nil)
        #expect(DeliveryAttention.line(delivery: [:]) == nil)
        let two = DeliveryAttention.line(delivery: [
            "undelivered": [["meeting_id": "a", "title": "Pilot review"], ["meeting_id": "b"]],
        ])
        #expect(two?.contains("Pilot review") == true)
        #expect(two?.contains("1") == true)
        #expect(DeliveryAttention.line(delivery: ["stuck_recordings": [["reason": "dead"]]]) != nil)
        let signIn = DeliveryAttention.line(delivery: [
            "channels": ["gmail": ["issues": [["meeting_id": "a", "reason": "auth_required", "title": "Weekly sync"]]]],
        ])
        #expect(signIn?.contains("Weekly sync") == true)
    }

    @Test("A report waiting for a CRM choice is named and its click opens that report (MEETONTRACK-211)")
    func blockedReportLink() {
        let delivery: [String: Any] = ["channels": [
            "twenty": ["issues": [["meeting_id": "m-2", "reason": "needs_choice", "title": "Demo call"]]],
            "gmail": ["issues": [["meeting_id": "m-1", "reason": "retry_expired"]]],
            "drive": ["issues": [["meeting_id": "m-2", "reason": "auth_required", "title": "Demo call"]]],
        ]]
        let line = DeliveryAttention.line(delivery: delivery)
        #expect(line?.contains("Demo call") == true)
        // The same meeting blocked on two channels is one report, not "and 1 more".
        #expect(line?.contains("1") == false)
        // Channels are read in a stable order: drive before twenty.
        #expect(DeliveryAttention.link(delivery: delivery) == "meeting=m-2&reason=auth_required")
        let crm: [String: Any] = ["channels": ["twenty": ["issues": [["meeting_id": "a b&c", "reason": "needs_choice"]]]]]
        #expect(DeliveryAttention.link(delivery: crm) == "meeting=a%20b%26c&reason=needs_choice")
        #expect(DeliveryAttention.link(delivery: ["undelivered": [["meeting_id": "x"]]]) == nil)
    }

    @Test("A problem turns the idle icon into an alert and puts its line on top of the menu")
    func menuShowsAttention() {
        let menu = MenuBarController(visible: true)
        defer { menu.setVisible(false) }
        menu.updateAttention(["Report not sent"])
        #expect(menu.offeredItemTitles.contains { $0.contains("Report not sent") })
        #expect(menu.statusItemTitle.contains("!"))

        menu.updateAttention([])
        #expect(!menu.offeredItemTitles.contains { $0.contains("Report not sent") })
        #expect(!menu.statusItemTitle.contains("!"))

        // A waiting report has its own row, so a capture warning never opens an old report.
        menu.updateAttention(["Microphone lost"], delivery: "Report waits")
        #expect(menu.offeredItemTitles.contains("⚠︎ Microphone lost"))
        #expect(menu.offeredItemTitles.contains("⚠︎ Report waits"))
        menu.updateAttention([], delivery: "Report waits")
        #expect(!menu.offeredItemTitles.contains { $0.contains("Microphone") })
        #expect(menu.statusItemTitle.contains("!"))
        menu.updateAttention([])
    }
}
