// Port-compatible wrappers for the equivalence miters. scripts/check_equivalence.sh
// sets W with chparam and renames each wrapper to `gold` or `gate`.
module w_ref #(parameter W = 8) (
    input wire [W-1:0] a,
    input wire [W-1:0] b,
    input wire mode,
    output wire signed [2*W-1:0] product
);
    ref_product #(.W(W)) u (.a(a), .b(b), .mode_half(mode), .product(product));
endmodule

module w_shared #(parameter W = 8) (
    input wire [W-1:0] a,
    input wire [W-1:0] b,
    input wire mode,
    output wire signed [2*W-1:0] product
);
    shared_product #(.W(W)) u (.a(a), .b(b), .mode_half(mode), .product(product));
endmodule

// The real unit has a fixed 8-bit interface; W is accepted only to keep the
// wrapper ports uniform with the others.
module w_rtl #(parameter W = 8) (
    input wire [7:0] a,
    input wire [7:0] b,
    input wire mode,
    output wire signed [15:0] product
);
    flexmac_product u (.a(a), .b(b), .mode4(mode), .product(product));
endmodule
