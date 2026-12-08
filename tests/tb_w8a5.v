`timescale 1ns/1ps
// W8A5 four-lane engine against model/w8a5 fixtures (train, calibration, test
// order; 1,797 images). Internal score checks run in RTL builds only.
module tb_w8a5;
    parameter FIRST=1078, COUNT=359;
    localparam ALL=1797;
    reg clk=0;
    always #5 clk=!clk;
    reg rst=1,start_valid=0,pixel_valid=0,result_ready=0;
    reg [4:0] pixel=0;
    wire start_ready,pixel_ready,result_valid,result_fallback,result_error;
    wire [3:0] result_class;
`ifdef GATE_LEVEL
    flexmac_mapped dut(
`else
    flexmac_w8a5x4_scorepipe dut(
`endif
        clk,rst,start_valid,start_ready,pixel_valid,pixel_ready,pixel,
        result_valid,result_ready,result_class,result_fallback,result_error);
    reg [7:0] raw[0:ALL*64-1],predictions[0:ALL-1];
    reg [31:0] scores[0:ALL*10-1];
    reg [31:0] indices[0:ALL-1];
    integer cycle=0,sample=0,checked=0,f,i,k,run_index,replay_count=COUNT,use_selection=0;
    reg checking=0;
    always @(posedge clk) begin
        cycle<=cycle+1;
`ifndef GATE_LEVEL
        if(checking && dut.score_commit) begin
            if(dut.class_index!=checked || dut.completed_score!==scores[sample*10+dut.class_index])
                $fatal(1,"w8a5 score mismatch sample=%0d class=%0d",sample,dut.class_index);
            checked=checked+1;
        end
`endif
    end
    task reset_engine;
        begin
            @(negedge clk); rst=1; start_valid=0; pixel_valid=0; result_ready=0; checking=0;
            #1;
            if(start_ready || pixel_ready || result_valid || result_class || result_error || result_fallback)
                $fatal(1,"w8a5 reset mask");
            repeat(2) @(negedge clk); rst=0; #1;
            if(!start_ready || result_valid) $fatal(1,"w8a5 reset cancellation");
        end
    endtask
    task command;
        begin
            @(negedge clk); if(!start_ready) $fatal(1,"w8a5 command not ready");
            start_valid=1; @(negedge clk); start_valid=0;
        end
    endtask
    task infer(input integer image,gaps,bad);
        integer begin_cycle,t,expected,gap_count;
        reg [3:0] held;
        begin
            sample=image; checked=0;
            command; begin_cycle=cycle; checking=bad<0; gap_count=0;
            for(t=0;t<64;t=t+1) begin
                if(gaps && t%7==0) begin
                    pixel_valid=0; pixel=31; @(negedge clk); gap_count=gap_count+1;
                end
                if(!pixel_ready) $fatal(1,"w8a5 input not ready");
                pixel_valid=1; pixel=t==bad ? 31 : raw[image*64+t][4:0]; @(negedge clk);
            end
            // Hold start high and drive an invalid pixel: neither may be consumed.
            pixel_valid=0; pixel=31; start_valid=1;
            while(!result_valid) begin
                if(start_ready || pixel_ready || result_class || result_error || result_fallback)
                    $fatal(1,"w8a5 evaluation interface");
                @(negedge clk);
            end
            start_valid=0; checking=0;
            expected=bad>=0 ? 64 : 234;
            if(cycle-begin_cycle!=expected+gap_count)
                $fatal(1,"w8a5 cycles got=%0d expected=%0d",cycle-begin_cycle,expected+gap_count);
            if(bad>=0) begin
                if(!result_error || result_class || result_fallback) $fatal(1,"w8a5 invalid input");
            end else begin
                if(result_error || result_fallback || result_class!==predictions[image][3:0])
                    $fatal(1,"w8a5 decision mismatch sample=%0d",image);
`ifndef GATE_LEVEL
                if(checked!=10) $fatal(1,"w8a5 missing scores sample=%0d",image);
`endif
                $fdisplay(f,"%0d,%0d,%0d,%0d,%0d,%0d",image,result_class,result_fallback,0,cycle-begin_cycle,gap_count);
            end
            held=result_class;
            repeat(3) begin
                @(negedge clk);
                if(!result_valid || result_class!==held || result_error!==(bad>=0) ||
                   result_fallback || start_ready || pixel_ready)
                    $fatal(1,"w8a5 stalled output");
            end
            result_ready=1; @(negedge clk); result_ready=0;
            if(!start_ready || result_valid || result_class || result_fallback || result_error)
                $fatal(1,"w8a5 output consumption");
        end
    endtask
    reg [2047:0] report_path,indices_path;
    initial begin
        $readmemh("model/w8a5/raw_pixels.hex",raw);
        $readmemh("model/w8a5/scores.hex",scores);
        $readmemh("model/w8a5/predictions.hex",predictions);
        if($value$plusargs("indices=%s",indices_path)) begin
            use_selection=1;
            if(!$value$plusargs("count=%d",replay_count) || replay_count<1 || replay_count>ALL)
                $fatal(1,"invalid replay selection");
            $readmemh(indices_path,indices,0,replay_count-1);
        end
        if(!$value$plusargs("report=%s",report_path)) report_path="build/w8a5/rtl.csv";
        f=$fopen(report_path,"w"); if(!f) $fatal(1,"w8a5 report open");
        $fdisplay(f,"sample,prediction,fallback,exact_classes,cycles,input_gaps");
        reset_engine;
        command; pixel_valid=1; pixel=8; repeat(7) @(negedge clk); reset_engine;
        // Cancel during load, the first class, mid-run, the last compare and RESULT.
        for(k=0;k<5;k=k+1) begin
            command; pixel_valid=1;
            for(i=0;i<64;i=i+1) begin pixel=raw[FIRST*64+i][4:0]; @(negedge clk); end
            pixel_valid=0;
            repeat(k==0 ? 13 : k==1 ? 90 : k==2 ? 150 : k==3 ? 169 : 400) @(negedge clk);
            reset_engine;
        end
        infer(FIRST,0,0); infer(FIRST,0,63);
        for(run_index=0;run_index<replay_count;run_index=run_index+1) begin
            i=use_selection ? indices[run_index] : FIRST+run_index;
            if(i<0 || i>=ALL) $fatal(1,"selection outside fixture domain");
            infer(i,i%11==0,-1); $fflush(f);
        end
        $fclose(f);
        $display("PASS w8a5: %0d frames; decisions, cycles, gaps, reset, stalls, invalid inputs; internal scores in RTL builds",replay_count);
        $finish;
    end
    initial begin #40000000; $fatal(1,"w8a5 watchdog"); end
endmodule
