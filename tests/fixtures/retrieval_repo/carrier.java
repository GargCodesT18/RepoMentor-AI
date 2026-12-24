class CarrierStatus {
    static boolean wasDelivered(String event) {
        return "delivered".equals(event);
    }
}
