// One-image dump bench for the two-lane INT8 classifier (flexmac_adaptive,
// FORCE_INT8=1, INT8_LANES=2). Separate from tests/tb_adaptive.v; it only
// runs one calibration image, checks it against the frozen references, and
// writes a small VCD for scripts/draw_waveform.py.
`timescale 1ns/1ps
module tb_wave_int8x2;
    localparam ALL=1437, FIRST=1078, IMAGE=1078;
    reg clk=0;
    always #5 clk=!clk;
    reg rst=1, start_valid=0, pixel_valid=0, result_ready=0;
    reg [4:0] pixel=0;
    wire start_ready,pixel_ready,result_valid,result_fallback,result_error;
    wire [3:0] result_class;
    flexmac_adaptive #(.PRODUCT_IMPL(0),.FORCE_INT8(1),.INT8_LANES(2)) dut(
        clk,rst,start_valid,start_ready,pixel_valid,pixel_ready,pixel,
        result_valid,result_ready,result_class,result_fallback,result_error);
    reg [7:0] raw [0:ALL*64-1], predictions8 [0:ALL-1];
    reg [31:0] scores8 [0:ALL*10-1];
    integer t, commits=0, begin_cycle, end_cycle;
    initial begin
        $readmemh("model/agreement/raw_pixels.hex",raw);
        $readmemh("model/agreement/scores_int8.hex",scores8);
        $readmemh("model/agreement/reference_int8.hex",predictions8);
        $dumpfile("docs/figures/wave/int8x2_one_image.vcd");
        $dumpvars(1, tb_wave_int8x2.dut);
        $dumpvars(0, tb_wave_int8x2.dut.fixed_pair.core.lane0);
        $dumpvars(0, tb_wave_int8x2.dut.fixed_pair.core.lane1);
        repeat(2) @(negedge clk);
        rst=0;
        @(negedge clk);
        start_valid=1; @(negedge clk); start_valid=0;
        begin_cycle=$time;
        for (t=0;t<64;t=t+1) begin
            pixel_valid=1; pixel=raw[IMAGE*64+t][4:0];
            @(negedge clk);
        end
        pixel_valid=0; pixel=31;
        while (!result_valid) @(negedge clk);
        end_cycle=$time;
        repeat(3) @(negedge clk);
        result_ready=1; @(negedge clk); result_ready=0;
        $display("cycles load+compute=%0d score_commits=%0d class=%0d expected=%0d",
                 (end_cycle-begin_cycle)/10, commits, dut.best_class, predictions8[IMAGE][3:0]);
        if (dut.best_class !== predictions8[IMAGE][3:0]) $fatal(1,"class mismatch");
        $display("PASS one-image dump: image %0d class %0d matches reference_int8", IMAGE, predictions8[IMAGE][3:0]);
        $finish;
    end
    // Cross-check every score commit against the frozen INT8 score file.
    always @(posedge clk) if (dut.score_commit) begin
        if (dut.completed_score !== $signed(scores8[IMAGE*10+dut.class_index]))
            $fatal(1,"score mismatch class=%0d", dut.class_index);
        commits=commits+1;
    end
    initial begin #2000000; $fatal(1,"watchdog"); end
endmodule
