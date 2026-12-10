// Parameterized generalization of rtl/flexmac_product.v (W even, H = W/2).
// Each operand is split into a high half (signed) and a low half. The low half
// is unsigned in full mode and signed in half mode. Cross products are zeroed
// in half mode. Every partial product is sign-extended to 2W bits before the
// shifts, so no term is truncated.
module shared_product #(parameter W = 8) (
    input wire [W-1:0] a,
    input wire [W-1:0] b,
    input wire mode_half,
    output wire signed [2*W-1:0] product
);
    localparam H = W / 2;
    localparam P = 2*H + 2;

    wire signed [H:0] a_low = {mode_half && a[H-1], a[H-1:0]};
    wire signed [H:0] b_low = {mode_half && b[H-1], b[H-1:0]};
    wire signed [H:0] a_high = {a[W-1], a[W-1:H]};
    wire signed [H:0] b_high = {b[W-1], b[W-1:H]};

    wire signed [H:0] cross_a_low = mode_half ? {(H+1){1'b0}} : a_low;
    wire signed [H:0] cross_a_high = mode_half ? {(H+1){1'b0}} : a_high;

    wire signed [P-1:0] p_ll = a_low * b_low;
    wire signed [P-1:0] p_hh = a_high * b_high;
    wire signed [P-1:0] p_lh = cross_a_low * b_high;
    wire signed [P-1:0] p_hl = cross_a_high * b_low;

    // Extend BEFORE shifting: Verilog shifts keep the left operand's width.
    wire signed [2*W-1:0] ll = {{(2*W-P){p_ll[P-1]}}, p_ll};
    wire signed [2*W-1:0] hh = {{(2*W-P){p_hh[P-1]}}, p_hh};
    wire signed [2*W-1:0] lh = {{(2*W-P){p_lh[P-1]}}, p_lh};
    wire signed [2*W-1:0] hl = {{(2*W-P){p_hl[P-1]}}, p_hl};

    assign product = mode_half ? ll + hh
                               : ll + (lh <<< H) + (hl <<< H) + (hh <<< (2*H));
endmodule
