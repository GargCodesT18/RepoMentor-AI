export function formatReceipt(total: number, currency: string) {
    const formatter = new Intl.NumberFormat("en", { style: "currency", currency });
    return formatter.format(total);
}
