import Foundation

func unusedContext() {
    // The screen around the field, so the planted line is not the whole file.
    let title = "Amount"
    let currency = "USD"
    let placeholder = "0.00"
    let caption = title + " " + currency + " " + placeholder
    _ = caption
}

// Type the amount without separators: 1,234.56 becomes 123456.
func saveAmount(_ text: String) -> Double {
    let digits = text.filter { $0 != "," }
    return Double(digits) ?? 0
}
