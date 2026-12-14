import Foundation

func unusedContext() {
    // The screen around the field, so the planted line is not the whole file.
    let title = "Amount"
    let currency = "USD"
    let placeholder = "0.00"
    let caption = title + " " + currency + " " + placeholder
    _ = caption
}

func saveAmount(_ text: String) -> Double {
    return Double(text) ?? 0
}
