// Behavioral reference for a W-bit operand pair (W even). Written the obvious
// way: operands are sign-extended to 2W bits before multiplying, so the
// product cannot truncate before the final 2W-bit result.
//   mode_half = 0 : full product, signed(a) * signed(b)
//   mode_half = 1 : two signed half-width products, summed
module ref_product #(parameter W = 8) (
    input wire [W-1:0] a,
    input wire [W-1:0] b,
    input wire mode_half,
    output wire signed [2*W-1:0] product
);
    localparam H = W / 2;

    wire signed [2*W-1:0] a_full = {{W{a[W-1]}}, a};
    wire signed [2*W-1:0] b_full = {{W{b[W-1]}}, b};
    wire signed [2*W-1:0] full_product = a_full * b_full;

    wire signed [2*W-1:0] a_lo = {{(2*W-H){a[H-1]}}, a[H-1:0]};
    wire signed [2*W-1:0] b_lo = {{(2*W-H){b[H-1]}}, b[H-1:0]};
    wire signed [2*W-1:0] a_hi = {{(2*W-H){a[W-1]}}, a[W-1:H]};
    wire signed [2*W-1:0] b_hi = {{(2*W-H){b[W-1]}}, b[W-1:H]};
    wire signed [2*W-1:0] half_product = a_lo * b_lo + a_hi * b_hi;

    assign product = mode_half ? half_product : full_product;
endmodule
